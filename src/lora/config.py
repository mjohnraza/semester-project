"""LoRA and QLoRA fine-tuning configuration specifications."""
from typing import List, Optional
from pydantic import BaseModel, Field


class LoRAHyperparameters(BaseModel):
    r: int = Field(default=16, description="LoRA attention rank dimension")
    lora_alpha: int = Field(default=32, description="LoRA scaling alpha")
    lora_dropout: float = Field(default=0.05, description="LoRA dropout rate")
    target_modules: List[str] = Field(
        default_factory=lambda: ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]
    )
    bias: str = "none"
    task_type: str = "CAUSAL_LM"
    use_qlora_4bit: bool = True
    bnb_4bit_compute_dtype: str = "bfloat16"
    bnb_4bit_quant_type: str = "nf4"
    learning_rate: float = 2e-4
    batch_size: int = 4
    num_train_epochs: int = 3
    warmup_ratio: float = 0.03
    max_seq_length: int = 2048
    output_dir: str = "models/adapters/lora_recommender"


default_lora_config = LoRAHyperparameters()
