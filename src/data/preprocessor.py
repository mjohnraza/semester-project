"""Data cleaning, normalization, and deduplication pipeline."""
import re
from typing import Dict, List, Set, Tuple
from src.models.product import DigitalProduct


class DataPreprocessor:
    """Preprocesses raw scraped and seed product data."""

    @staticmethod
    def clean_text(text: str) -> str:
        """Strip non-printable characters, redundant whitespace, and normalize text."""
        if not text:
            return ""
        text = re.sub(r"\s+", " ", text)
        return text.strip()

    @classmethod
    def normalize_product(cls, product_dict: dict) -> dict:
        """Ensure canonical structure, sensible defaults, and clean strings."""
        data = product_dict.copy()
        data["name"] = cls.clean_text(data.get("name", ""))
        data["tagline"] = cls.clean_text(data.get("tagline", ""))
        data["description"] = cls.clean_text(data.get("description", ""))
        
        # Normalize features list
        features = data.get("features", [])
        data["features"] = [cls.clean_text(f) for f in features if f and len(f.strip()) > 1]
        
        # Normalize tags
        tags = data.get("tags", [])
        data["tags"] = list(set([cls.clean_text(t).lower() for t in tags if t]))
        
        # Ensure pricing structure
        if "pricing" not in data or not isinstance(data["pricing"], dict):
            data["pricing"] = {
                "model": "Freemium",
                "starting_price_usd_monthly": 0.0,
                "free_tier_available": True,
            }
            
        return data

    @classmethod
    def deduplicate_products(cls, products: List[DigitalProduct]) -> Tuple[List[DigitalProduct], int]:
        """Deduplicate products by id and normalized name."""
        seen_ids: Set[str] = set()
        seen_names: Set[str] = set()
        unique_products: List[DigitalProduct] = []
        duplicates_removed = 0

        for prod in products:
            normalized_name = re.sub(r"[^a-zA-Z0-9]", "", prod.name.lower())
            if prod.id in seen_ids or normalized_name in seen_names:
                duplicates_removed += 1
                continue
            seen_ids.add(prod.id)
            seen_names.add(normalized_name)
            unique_products.append(prod)

        return unique_products, duplicates_removed

    @staticmethod
    def create_searchable_document(product: DigitalProduct) -> str:
        """Create a dense representation combining all attributes for indexing."""
        parts = [
            f"Product: {product.name}",
            f"Tagline: {product.tagline}",
            f"Category: {product.category.value}",
            f"Description: {product.description}",
            f"Features: {', '.join(product.features)}",
            f"Tags: {', '.join(product.tags)}",
            f"Pricing: {product.pricing.model.value} (Free tier: {product.pricing.free_tier_available})",
            f"License: {product.license}",
            f"Tech Stack: {', '.join(product.technical_stack)}",
            f"Integrations: {', '.join(product.integrations)}",
        ]
        return "\n".join(parts)
