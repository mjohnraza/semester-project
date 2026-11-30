"""LoRA / QLoRA fine-tuning execution pipeline.

This module trains a real PEFT adapter with Transformers ``Trainer``. It never
fabricates metrics: if the optional ML stack, a base model, or a usable dataset
is missing, it raises :class:`LoRATrainingUnavailable` with an actionable
remediation message. The API surfaces that as HTTP 501.

Training requires the optional ``lora`` extra (torch, transformers, peft,
datasets, accelerate). 4-bit QLoRA additionally requires a CUDA device and
``bitsandbytes``.
"""
from __future__ import annotations

import inspect
import json
import logging
import shutil
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from src.config import settings
from src.lora.config import LoRAHyperparameters, default_lora_config
from src.lora.dataset import LoRADatasetGenerator, validate_instruction_dataset
from src.lora.versions import archive_adapter

logger = logging.getLogger(__name__)

_REQUIRED_MODULES = ("torch", "transformers", "peft", "datasets")
_ADAPTER_WEIGHT_FILES = (
    "adapter_model.safetensors",
    "adapter_model.bin",
    "adapter_model.pth",
)


class LoRATrainingUnavailable(RuntimeError):
    """Raised when genuine training cannot run in this environment."""

    def __init__(self, reason: str, remediation: str):
        super().__init__(reason)
        self.reason = reason
        self.remediation = remediation


@dataclass
class AdapterArtifacts:
    """Files that prove a trained adapter exists on disk."""

    config_file: Optional[Path]
    weight_file: Optional[Path]

    @property
    def complete(self) -> bool:
        return self.config_file is not None and self.weight_file is not None


def inspect_adapter(adapter_dir: str | Path) -> AdapterArtifacts:
    """Return the PEFT config and weight artifacts without importing torch."""
    path = Path(adapter_dir)
    if not path.exists():
        return AdapterArtifacts(None, None)
    config_file = path / "adapter_config.json"
    weight_file = next(
        (path / name for name in _ADAPTER_WEIGHT_FILES if (path / name).is_file()),
        None,
    )
    return AdapterArtifacts(config_file if config_file.is_file() else None, weight_file)


def missing_training_dependencies() -> List[str]:
    """Return the optional ML packages that are not importable."""
    import importlib.util

    return [name for name in _REQUIRED_MODULES if importlib.util.find_spec(name) is None]


def _import_failure(exc: ImportError) -> LoRATrainingUnavailable:
    """Turn an unusable ML install into an actionable 501 instead of a crash."""
    from importlib.metadata import PackageNotFoundError, version

    def describe(name: str) -> str:
        try:
            return f"{name} {version(name)}"
        except PackageNotFoundError:
            return f"{name} (missing)"

    installed = ", ".join(
        describe(name) for name in ("datasets", "huggingface_hub", "transformers", "peft")
    )
    return LoRATrainingUnavailable(
        f"The ML stack is installed but cannot be imported: {exc} [{installed}].",
        "Install a consistent set: for transformers 4.x use "
        '`pip install "datasets>=2.17,<5"`; or move the whole stack to the current '
        'release line with `pip install "transformers>=5.6" "huggingface-hub>=1.31" '
        '"datasets>=5"`. Then re-check GET /api/lora/status.',
    )


def resolve_training_model() -> str:
    """Return the configured base model identifier/path."""
    return (settings.lora_training_model or settings.base_llm_model).strip()


def effective_lora_config() -> LoRAHyperparameters:
    """Return the hyperparameters a training run will actually use."""
    return default_lora_config.model_copy(
        update={"num_train_epochs": settings.lora_train_epochs}
    )


def training_readiness() -> Dict[str, Any]:
    """Describe whether training can run, with every blocker and its fix."""
    model_name = resolve_training_model()
    blockers: List[str] = []
    notes: List[str] = []

    if not settings.lora_training_enabled:
        blockers.append(
            "LORA_TRAINING_ENABLED is false. Set it to true to allow training runs."
        )

    missing = missing_training_dependencies()
    if missing:
        blockers.append(
            "Missing optional ML dependencies: "
            + ", ".join(missing)
            + '. Install with: uv pip install -e ".[lora]"'
        )

    model_path = Path(model_name)
    if not model_path.exists() and not settings.lora_allow_model_download:
        blockers.append(
            f"Base model '{model_name}' is not available locally and model downloads are "
            "disabled. Set LORA_TRAINING_MODEL to a local model directory, or set "
            "LORA_ALLOW_MODEL_DOWNLOAD=true to fetch it from Hugging Face."
        )

    dataset_path = Path(settings.lora_dataset_file)
    if dataset_path.exists():
        sample_count = _count_jsonl_records(dataset_path)
        if sample_count < 2:
            blockers.append(
                f"{dataset_path} has {sample_count} sample(s); at least 2 are required "
                "for a train/evaluation split."
            )
    else:
        notes.append(
            f"{dataset_path} does not exist yet; the curated starter dataset will be "
            "generated when training starts."
        )

    quantized = False
    if default_lora_config.use_qlora_4bit:
        try:
            import torch

            if torch.cuda.is_available():
                import importlib.util

                if importlib.util.find_spec("bitsandbytes") is not None:
                    quantized = True
                else:
                    notes.append(
                        "4-bit QLoRA requested but bitsandbytes is missing; training will "
                        "fall back to standard LoRA."
                    )
            else:
                notes.append(
                    "4-bit QLoRA requested but no CUDA device is available; training will "
                    "run standard LoRA on CPU."
                )
        except Exception:  # pragma: no cover - torch is a declared optional dependency
            notes.append("CUDA/QLoRA capability could not be detected.")

    return {
        "ready": not blockers,
        "blockers": blockers,
        "notes": notes,
        "model": model_name,
        "dataset_file": str(dataset_path),
        "quantization": "4bit" if quantized else "none",
    }


def _count_jsonl_records(path: Path) -> int:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return sum(1 for line in handle if line.strip())
    except OSError:
        return 0


def _load_records(dataset_path: Path) -> List[Dict[str, Any]]:
    import json

    records: List[Dict[str, Any]] = []
    with open(dataset_path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            if not isinstance(item, dict) or not item.get("output"):
                raise LoRATrainingUnavailable(
                    f"Invalid training record in {dataset_path}: every line must be a JSON "
                    "object with instruction/input/output fields.",
                    "Regenerate the dataset with src.lora.dataset.LoRADatasetGenerator or fix "
                    "the JSONL file.",
                )
            records.append(item)
    return records


def _format_prompt(tokenizer: Any, record: Dict[str, Any]) -> tuple[str, str]:
    """Return (prompt_text, target_text) for one instruction record."""
    instruction = str(record.get("instruction", ""))
    user_input = str(record.get("input", ""))
    output = str(record.get("output", ""))

    messages = [
        {"role": "system", "content": instruction},
        {"role": "user", "content": user_input},
    ]
    if getattr(tokenizer, "chat_template", None):
        prompt_text = tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
    else:
        prompt_text = (
            f"### Instruction:\n{instruction}\n\n"
            f"### Input:\n{user_input}\n\n### Response:\n"
        )

    eos = getattr(tokenizer, "eos_token", None) or ""
    return prompt_text, f"{output}{eos}"


def _tokenize_record(
    tokenizer: Any, record: Dict[str, Any], max_seq_length: int
) -> Dict[str, List[int]]:
    prompt_text, target_text = _format_prompt(tokenizer, record)

    prompt_ids = tokenizer(prompt_text, add_special_tokens=False)["input_ids"]
    encoded = tokenizer(
        prompt_text + target_text,
        add_special_tokens=False,
        truncation=True,
        max_length=max_seq_length,
    )
    input_ids = list(encoded["input_ids"])
    attention_mask = list(encoded["attention_mask"])
    labels = list(input_ids)

    # Train only on the assistant completion.
    prompt_length = min(len(prompt_ids), len(labels))
    labels[:prompt_length] = [-100] * prompt_length

    return {
        "input_ids": input_ids,
        "attention_mask": attention_mask,
        "labels": labels,
    }


def _build_collator(tokenizer: Any):
    import torch

    pad_id = tokenizer.pad_token_id
    if pad_id is None:
        pad_id = tokenizer.eos_token_id
    if pad_id is None:
        raise LoRATrainingUnavailable(
            "The tokenizer has no pad_token_id or eos_token_id.",
            "Use a causal-LM tokenizer that defines an EOS token.",
        )

    def collate(features: Sequence[Dict[str, List[int]]]) -> Dict[str, Any]:
        max_length = max(len(item["input_ids"]) for item in features)
        input_ids, attention_mask, labels = [], [], []
        for item in features:
            padding = max_length - len(item["input_ids"])
            input_ids.append(item["input_ids"] + [pad_id] * padding)
            attention_mask.append(item["attention_mask"] + [0] * padding)
            labels.append(item["labels"] + [-100] * padding)
        return {
            "input_ids": torch.tensor(input_ids, dtype=torch.long),
            "attention_mask": torch.tensor(attention_mask, dtype=torch.long),
            "labels": torch.tensor(labels, dtype=torch.long),
        }

    return collate


class LoRATrainer:
    """Trains a PEFT LoRA adapter and persists real weight tensors."""

    def __init__(self, config: Optional[LoRAHyperparameters] = None):
        # An explicit config wins; otherwise honour LORA_TRAIN_EPOCHS.
        self.config = config or effective_lora_config()

    def _load_model_and_tokenizer(self, model_name: str, use_4bit: bool):
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
        except ImportError as exc:
            raise _import_failure(exc) from exc

        tokenizer = AutoTokenizer.from_pretrained(model_name, use_fast=True)
        if tokenizer.pad_token is None:
            tokenizer.pad_token = tokenizer.eos_token
        tokenizer.padding_side = "right"

        load_kwargs: Dict[str, Any] = {"trust_remote_code": False}
        cuda = torch.cuda.is_available()
        if cuda:
            load_kwargs["device_map"] = "auto"
            use_bf16 = bool(getattr(torch.cuda, "is_bf16_supported", lambda: False)())
            load_kwargs["torch_dtype"] = torch.bfloat16 if use_bf16 else torch.float16
        else:
            load_kwargs["torch_dtype"] = torch.float32

        if use_4bit:
            from transformers import BitsAndBytesConfig

            load_kwargs["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_quant_type=self.config.bnb_4bit_quant_type,
                bnb_4bit_compute_dtype=torch.bfloat16,
                bnb_4bit_use_double_quant=True,
            )

        # Transformers 5 renamed torch_dtype to dtype; keep both supported.
        import transformers

        if int(transformers.__version__.split(".")[0]) >= 5:
            load_kwargs["dtype"] = load_kwargs.pop("torch_dtype")

        model = AutoModelForCausalLM.from_pretrained(model_name, **load_kwargs)
        return model, tokenizer, cuda, use_4bit

    def _apply_adapter(self, model: Any, use_4bit: bool):
        try:
            from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
        except ImportError as exc:
            raise _import_failure(exc) from exc

        if use_4bit:
            model = prepare_model_for_kbit_training(model)

        model.config.use_cache = False
        if hasattr(model, "gradient_checkpointing_enable"):
            try:
                model.gradient_checkpointing_enable()
            except Exception:  # pragma: no cover - model-specific
                logger.debug("Gradient checkpointing is unavailable for this model.")

        available_modules = {name.split(".")[-1] for name, _ in model.named_modules()}
        target_modules = [
            module for module in self.config.target_modules if module in available_modules
        ]
        if not target_modules:
            target_modules = [
                module
                for module in ("q_proj", "k_proj", "v_proj", "o_proj")
                if module in available_modules
            ]
        if not target_modules:
            raise LoRATrainingUnavailable(
                "None of the configured LoRA target modules exist in this base model.",
                "Set LoRAHyperparameters.target_modules to projection layers that the model "
                "actually defines (for example c_attn for GPT-2 style models).",
            )

        peft_config = LoraConfig(
            r=self.config.r,
            lora_alpha=self.config.lora_alpha,
            lora_dropout=self.config.lora_dropout,
            target_modules=target_modules,
            bias=self.config.bias,
            task_type=self.config.task_type,
        )
        model = get_peft_model(model, peft_config)
        model.print_trainable_parameters()
        return model, target_modules

    def train(self, dataset_path: str = "data/lora_train_dataset.jsonl") -> Dict[str, Any]:
        """Run real LoRA/QLoRA fine-tuning and return measured metrics.

        Raises:
            LoRATrainingUnavailable: when the run cannot be performed honestly.
        """
        if not settings.lora_training_enabled:
            raise LoRATrainingUnavailable(
                training_readiness()["blockers"][0],
                "Set LORA_TRAINING_ENABLED=true in .env (and configure a base model) to "
                "enable adapter training.",
            )

        missing = missing_training_dependencies()
        if missing:
            raise LoRATrainingUnavailable(
                "Missing optional ML dependencies: " + ", ".join(missing),
                'Install the training extra with: uv pip install -e ".[lora]"',
            )

        model_name = resolve_training_model()
        if not Path(model_name).exists() and not settings.lora_allow_model_download:
            raise LoRATrainingUnavailable(
                f"Base model '{model_name}' is not available locally and "
                "LORA_ALLOW_MODEL_DOWNLOAD is false.",
                "Point LORA_TRAINING_MODEL at a local model directory, or set "
                "LORA_ALLOW_MODEL_DOWNLOAD=true to download it from Hugging Face.",
            )

        dataset_file = Path(dataset_path)
        if not dataset_file.exists():
            generated = LoRADatasetGenerator.create_curated_dataset(str(dataset_file))
            logger.info("Generated curated LoRA dataset with %s samples", generated)

        dataset_errors = validate_instruction_dataset(str(dataset_file))
        if dataset_errors:
            raise LoRATrainingUnavailable(
                "Invalid LoRA dataset: " + "; ".join(dataset_errors),
                "Regenerate the dataset with src.lora.dataset.LoRADatasetGenerator or fix "
                "the JSONL file.",
            )

        records = _load_records(dataset_file)
        if len(records) < 2:
            raise LoRATrainingUnavailable(
                f"Dataset {dataset_file} contains {len(records)} usable record(s); at least "
                "2 are required for a train/evaluation split.",
                "Add more instruction records to the JSONL dataset.",
            )

        try:
            import torch
            from datasets import Dataset
            from transformers import Trainer, TrainingArguments
        except ImportError as exc:
            raise _import_failure(exc) from exc

        started_at = datetime.now(timezone.utc)
        started = time.perf_counter()
        import torch as _torch_for_seed
        _torch_for_seed.manual_seed(settings.lora_random_seed)
        if _torch_for_seed.cuda.is_available():
            _torch_for_seed.cuda.manual_seed_all(settings.lora_random_seed)
        del _torch_for_seed
        use_4bit = bool(self.config.use_qlora_4bit and torch.cuda.is_available())
        if use_4bit:
            import importlib.util

            use_4bit = importlib.util.find_spec("bitsandbytes") is not None

        logger.info(
            "Starting real LoRA training: model=%s samples=%s qlora_4bit=%s",
            model_name,
            len(records),
            use_4bit,
        )

        model, tokenizer, cuda, use_4bit = self._load_model_and_tokenizer(model_name, use_4bit)
        model, target_modules = self._apply_adapter(model, use_4bit)

        tokenized = [
            _tokenize_record(tokenizer, record, self.config.max_seq_length)
            for record in records
        ]
        tokenized = [item for item in tokenized if item["input_ids"] and any(
            label != -100 for label in item["labels"]
        )]
        if len(tokenized) < 2:
            raise LoRATrainingUnavailable(
                "Tokenization produced fewer than 2 non-empty training examples.",
                "Check the dataset content and the tokenizer's chat template.",
            )

        split = Dataset.from_list(tokenized).train_test_split(
            test_size=settings.lora_eval_ratio, seed=settings.lora_random_seed
        )
        train_dataset = split["train"]
        eval_dataset = split["test"] if len(split["test"]) > 0 else None

        allowed = set(inspect.signature(TrainingArguments.__init__).parameters)
        argument_kwargs: Dict[str, Any] = {
            "output_dir": str(Path(self.config.output_dir) / "_trainer_run"),
            "per_device_train_batch_size": self.config.batch_size,
            "gradient_accumulation_steps": settings.lora_gradient_accumulation_steps,
            "learning_rate": self.config.learning_rate,
            "num_train_epochs": self.config.num_train_epochs,
            "warmup_ratio": self.config.warmup_ratio,
            "logging_steps": 1,
            "save_strategy": "no",
            "report_to": [],
            "remove_unused_columns": False,
            "use_cpu": not cuda,
            "fp16": bool(cuda and not torch.cuda.is_bf16_supported()),
            "bf16": bool(cuda and torch.cuda.is_bf16_supported()),
        }
        if eval_dataset is not None:
            argument_kwargs["eval_strategy" if "eval_strategy" in allowed else "evaluation_strategy"] = "epoch"
        else:
            argument_kwargs["eval_strategy" if "eval_strategy" in allowed else "evaluation_strategy"] = "no"

        training_args = TrainingArguments(
            **{key: value for key, value in argument_kwargs.items() if key in allowed}
        )

        trainer_kwargs: Dict[str, Any] = {
            "model": model,
            "args": training_args,
            "train_dataset": train_dataset,
            "data_collator": _build_collator(tokenizer),
        }
        if eval_dataset is not None:
            trainer_kwargs["eval_dataset"] = eval_dataset
        trainer_parameters = inspect.signature(Trainer.__init__).parameters
        if "processing_class" in trainer_parameters:
            trainer_kwargs["processing_class"] = tokenizer
        elif "tokenizer" in trainer_parameters:  # pragma: no cover - older Transformers
            trainer_kwargs["tokenizer"] = tokenizer

        trainer = Trainer(**trainer_kwargs)
        train_result = trainer.train()
        eval_metrics = trainer.evaluate() if eval_dataset is not None else {}

        out_dir = Path(self.config.output_dir)
        archived_previous = archive_adapter(out_dir)
        if archived_previous is not None:
            logger.info("Archived previous adapter to %s", archived_previous)
        out_dir.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(str(out_dir))
        tokenizer.save_pretrained(str(out_dir))

        # Trainer may create its own output directory; do not leave run debris
        # next to the adapter artifacts.
        shutil.rmtree(out_dir / "_trainer_run", ignore_errors=True)

        artifacts = inspect_adapter(out_dir)
        if not artifacts.complete:
            raise RuntimeError(
                "Training finished but PEFT adapter weights were not written to "
                f"{out_dir}. Refusing to report success."
            )

        # Drop any cached model/tokenizer so the new weights are loaded.
        try:
            from src.lora.inference import invalidate_model_cache

            invalidate_model_cache(out_dir)
            if str(settings.lora_adapter_path) != str(out_dir):
                invalidate_model_cache(settings.lora_adapter_path)
        except Exception:  # pragma: no cover - cache invalidation is best-effort
            logger.debug("Could not invalidate LoRA model cache", exc_info=True)

        duration = round(time.perf_counter() - started, 2)
        train_loss = train_result.metrics.get("train_loss")
        eval_loss = eval_metrics.get("eval_loss")

        manifest = {
            "status": "trained",
            "base_model": model_name,
            "adapter_type": "QLoRA" if use_4bit else "LoRA",
            "adapter_path": str(out_dir),
            "adapter_files": sorted(
                path.name for path in out_dir.iterdir() if path.is_file()
            ),
            "target_modules": target_modules,
            "quantization": "4bit" if use_4bit else "none",
            "device": "cuda" if cuda else "cpu",
            "train_loss": round(float(train_loss), 6) if train_loss is not None else None,
            "eval_loss": round(float(eval_loss), 6) if eval_loss is not None else None,
            "num_samples": len(tokenized),
            "train_samples": len(train_dataset),
            "eval_samples": len(eval_dataset) if eval_dataset is not None else 0,
            "epochs": self.config.num_train_epochs,
            "duration_seconds": duration,
            "adapter_version": started_at.isoformat(),
            "random_seed": settings.lora_random_seed,
            "started_at": started_at.isoformat(),
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "hyperparameters": self.config.model_dump(),
        }
        (out_dir / "training_manifest.json").write_text(
            json.dumps(manifest, indent=2), encoding="utf-8"
        )

        logger.info(
            "LoRA training completed in %ss (train_loss=%s eval_loss=%s)",
            duration,
            manifest["train_loss"],
            manifest["eval_loss"],
        )
        return manifest
