import re


_NVIDIA_VRAM = {
    "RTX 5090": "32GB",
    "RTX 5080": "16GB",
    "RTX 5070 TI": "16GB",
    "RTX 5070": "12GB",
    "RTX 3090": "24GB",
    "RTX 3090 TI": "24GB",
    "RTX 4090": "24GB",
    "RTX 4080": "16GB",
    "RTX 4080 SUPER": "16GB",
    "RTX 4070 TI SUPER": "16GB",
    "RTX 4070 TI": "12GB",
    "RTX 4070 SUPER": "12GB",
    "RTX 4070": "12GB",
    "RTX 4060 TI": "8GB",
    "RTX 4060": "8GB",
}
_BOARD_BRANDS = ("ASUS", "MSI", "Gigabyte")


def expand_model_query(value):
    from pcdeal.scanner import norm_model

    original = re.sub(r"\s+", " ", (value or "").strip())
    if not original:
        return []
    model = norm_model(original)
    if not model:
        return [original]
    variants = [model.title()]
    upper = model.upper()
    if upper.startswith("RTX "):
        suffix = upper[4:]
        variants.extend([f"GeForce {suffix}", f"NVIDIA {suffix}", f"RTX{suffix.replace(' ', '')}"])
        if upper in _NVIDIA_VRAM:
            variants.append(f"{suffix.split()[0]} {_NVIDIA_VRAM[upper]}")
        variants.extend(f"{brand} {model.title()}" for brand in _BOARD_BRANDS)
    elif upper.startswith("RYZEN "):
        variants.extend([f"AMD {model.title()}", model.title().replace("Ryzen ", "Ryzen-")])
    elif upper.startswith("CORE "):
        variants.extend([f"Intel {model.title()}", model.title().replace("Core ", "Core-")])
    elif upper.startswith("ECC DDR") or upper.startswith("DDR"):
        variants.extend([f"{model.title()} ECC RAM", f"ECC {model.title()}"])
    result, seen = [], set()
    for variant in variants:
        key = variant.casefold()
        if key not in seen:
            seen.add(key)
            result.append(variant)
    return result


def build_search_terms(config):
    crawl = config.get("crawl", {})
    terms = []
    for model in crawl.get("model_watchlist", []):
        terms.extend(("High-priority model", term) for term in expand_model_query(model))
    for category, category_terms in crawl.get("category_queries", {}).items():
        terms.extend((category, term.strip()) for term in category_terms)
    unique, seen = [], set()
    for category, term in terms:
        key = term.casefold()
        if key not in seen:
            seen.add(key)
            unique.append((category, term))
    return unique
