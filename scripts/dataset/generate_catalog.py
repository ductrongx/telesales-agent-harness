"""Generate the expanded Team catalog from local, synthetic product seeds."""

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRODUCT_SEEDS = [('GD', 'Bep tu NhaViet', 'gia-dung/bep-tu', 'NhaViet', 1190000),
 ('GD', 'Noi com dien NhaViet', 'gia-dung/noi-com-dien', 'NhaViet', 790000),
 ('GD', 'Noi chien khong dau NhaViet', 'gia-dung/noi-chien-khong-dau', 'NhaViet', 1390000),
 ('GD', 'May xay sinh to NhaViet', 'gia-dung/may-xay', 'NhaViet', 590000),
 ('GD', 'Am dun sieu toc NhaViet', 'gia-dung/am-dun', 'NhaViet', 290000),
 ('GD', 'Quat dung NhaViet', 'gia-dung/quat-dung', 'NhaViet', 690000),
 ('GD', 'May hut bui NhaViet', 'gia-dung/may-hut-bui', 'NhaViet', 1490000),
 ('GD', 'May say toc NhaViet', 'gia-dung/may-say-toc', 'NhaViet', 390000),
 ('GD', 'Ban ui hoi nuoc NhaViet', 'gia-dung/ban-ui', 'NhaViet', 490000),
 ('GD', 'Lo vi song NhaViet', 'gia-dung/lo-vi-song', 'NhaViet', 1890000),
 ('TT', 'Ao thun VietForm', 'thoi-trang/ao-thun', 'VietForm', 159000),
 ('TT', 'Ao polo VietForm', 'thoi-trang/ao-polo', 'VietForm', 249000),
 ('TT', 'Ao so mi VietForm', 'thoi-trang/ao-so-mi', 'VietForm', 319000),
 ('TT', 'Ao khoac VietForm', 'thoi-trang/ao-khoac', 'VietForm', 419000),
 ('TT', 'Quan jeans VietForm', 'thoi-trang/quan-jeans', 'VietForm', 449000),
 ('TT', 'Quan jogger VietForm', 'thoi-trang/quan-jogger', 'VietForm', 289000),
 ('TT', 'Giay sneaker VietForm', 'thoi-trang/giay-sneaker', 'VietForm', 499000),
 ('TT', 'Dep quai ngang VietForm', 'thoi-trang/dep', 'VietForm', 189000),
 ('TT', 'Tui deo cheo VietForm', 'thoi-trang/tui-deo-cheo', 'VietForm', 259000),
 ('TT', 'Ba lo VietForm', 'thoi-trang/ba-lo', 'VietForm', 349000),
 ('MB', 'Binh sua BeNha', 'me-be/binh-sua', 'BeNha', 159000),
 ('MB', 'Coc tap uong BeNha', 'me-be/coc-tap-uong', 'BeNha', 129000),
 ('MB', 'Khan tam BeNha', 'me-be/khan-tam', 'BeNha', 139000),
 ('MB', 'Yem an dam BeNha', 'me-be/yem-an-dam', 'BeNha', 79000),
 ('MB', 'Bo thia an dam BeNha', 'me-be/thia-an-dam', 'BeNha', 89000),
 ('MB', 'Hop chia sua BeNha', 'me-be/hop-chia-sua', 'BeNha', 99000),
 ('MB', 'Tham choi BeNha', 'me-be/tham-choi', 'BeNha', 329000),
 ('MB', 'Chau tam BeNha', 'me-be/chau-tam', 'BeNha', 249000),
 ('MB', 'Ghe an dam BeNha', 'me-be/ghe-an-dam', 'BeNha', 699000),
 ('MB', 'May tiet trung binh sua BeNha', 'me-be/may-tiet-trung', 'BeNha', 1090000)]


def main():
    source = json.loads((ROOT / "dataset/btc/catalog/products.json").read_bytes())
    additions = []
    counts = Counter()
    for group, name, category, brand, base_price in PRODUCT_SEEDS:
        counts[group] += 1
        plus_surcharge = 150_000 if group == "GD" else 50_000
        for tier, surcharge, stock in (("Basic", 0, 30), ("Plus", plus_surcharge, 20)):
            model = f"{group}-{counts[group]:02d}-{tier}"
            additions.append({
                "sku": f"SKU-TEAM-{model.upper()}",
                "name": f"{name} {tier}",
                "category": category,
                "brand": brand,
                "list_price_vnd": base_price + surcharge,
                "attributes": {"model": model},
                "stock": stock,
                "variants": [],
            })

    products = source["products"] + additions
    sku_count = len({product["sku"] for product in products})
    if len(additions) != 60 or len(products) != 100 or sku_count != 100:
        raise ValueError("Expected 40 original and 60 new products with unique SKUs")

    output = ROOT / "dataset/generated/catalog/products.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps({**source, "products": products}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print("Generated 60 synthetic SKUs locally. Expanded catalog: 100 unique SKUs.")


if __name__ == "__main__":
    main()
