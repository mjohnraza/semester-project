"""Product catalog repository and dataset manager."""
import json
import logging
from pathlib import Path
from typing import Dict, List, Optional
from src.config import settings
from src.models.product import DigitalProduct, ProductCategory
from src.data.preprocessor import DataPreprocessor

logger = logging.getLogger(__name__)


class ProductCatalog:
    """In-memory managed repository of digital products with disk sync."""

    def __init__(self, data_file: Optional[str] = None):
        self.data_file = Path(data_file or settings.seed_data_file)
        self._products: Dict[str, DigitalProduct] = {}
        self.load()

    def load(self) -> None:
        """Load and normalize product dataset from JSON."""
        if not self.data_file.exists():
            logger.warning(f"Data file {self.data_file} not found; initializing empty catalog.")
            return

        try:
            with open(self.data_file, "r", encoding="utf-8") as f:
                raw_items = json.load(f)

            parsed: List[DigitalProduct] = []
            for item in raw_items:
                normalized = DataPreprocessor.normalize_product(item)
                parsed.append(DigitalProduct(**normalized))

            unique_prods, dups = DataPreprocessor.deduplicate_products(parsed)
            self._products = {p.id: p for p in unique_prods}
            logger.info(f"Loaded {len(self._products)} products into catalog (deduped {dups}).")
        except Exception as e:
            logger.error(f"Error loading product catalog: {e}", exc_info=True)

    def get_all(self) -> List[DigitalProduct]:
        return list(self._products.values())

    def get_by_id(self, product_id: str) -> Optional[DigitalProduct]:
        return self._products.get(product_id)

    def filter_by_category(self, category: ProductCategory) -> List[DigitalProduct]:
        return [p for p in self._products.values() if p.category == category]

    def add_product(self, product: DigitalProduct) -> None:
        self._products[product.id] = product

    def save(self) -> None:
        """Persist catalog back to file."""
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        with open(self.data_file, "w", encoding="utf-8") as f:
            data = [p.model_dump(mode="json") for p in self._products.values()]
            json.dump(data, f, indent=2, default=str)


# Global singleton instance
catalog = ProductCatalog()
