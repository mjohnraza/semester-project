---
name: digital-product-researcher
description: Discovers, extracts, and parses digital products from web pages using Firecrawl and Playwright MCP.
---

# Digital Product Researcher Skill

This skill coordinates web data extraction for digital products (AI tools, SaaS, dev tools, APIs, and courses).

## When to Use
- When a user query references external URLs or unindexed digital products.
- When live pricing or feature updates must be fetched from official documentation.
- When web pages require JavaScript rendering or dynamic DOM interaction via Playwright MCP.

## Capabilities
1. **Firecrawl Scraping**: Clean markdown conversion with schema normalization.
2. **Playwright MCP Integration**: Dynamic web navigation, element inspection, and screenshot verification.
3. **Product Normalization**: Formats scraped content into standard `DigitalProduct` schemas.

## Usage Example
```python
from src.data.crawler import crawler

# Scrape live product page
result = await crawler.scrape_url("https://qdrant.tech")
product = await crawler.extract_product_schema(result)
```
