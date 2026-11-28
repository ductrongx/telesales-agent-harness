"""Generate the expanded Team catalog from local, synthetic product seeds."""

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRODUCT_SEEDS = [('GD', 'Bếp từ NhaViet', 'gia-dung/bep-tu', 'NhaViet', 1190000),
 ('GD', 'Nồi cơm điện NhaViet', 'gia-dung/noi-com-dien', 'NhaViet', 790000),
 ('GD', 'Nồi chiên không dầu NhaViet', 'gia-dung/noi-chien-khong-dau', 'NhaViet', 1390000),
 ('GD', 'Máy xay sinh tố NhaViet', 'gia-dung/may-xay', 'NhaViet', 590000),
 ('GD', 'Ấm đun siêu tốc NhaViet', 'gia-dung/am-dun', 'NhaViet', 290000),
 ('GD', 'Quạt đứng NhaViet', 'gia-dung/quat-dung', 'NhaViet', 690000),
 ('GD', 'Máy hút bụi NhaViet', 'gia-dung/may-hut-bui', 'NhaViet', 1490000),
 ('GD', 'Máy sấy tóc NhaViet', 'gia-dung/may-say-toc', 'NhaViet', 390000),
 ('GD', 'Bàn ủi hơi nước NhaViet', 'gia-dung/ban-ui', 'NhaViet', 490000),
 ('GD', 'Lò vi sóng NhaViet', 'gia-dung/lo-vi-song', 'NhaViet', 1890000),
 ('TT', 'Áo thun VietForm', 'thoi-trang/ao-thun', 'VietForm', 159000),
 ('TT', 'Áo polo VietForm', 'thoi-trang/ao-polo', 'VietForm', 249000),
 ('TT', 'Áo sơ mi VietForm', 'thoi-trang/ao-so-mi', 'VietForm', 319000),
 ('TT', 'Áo khoác VietForm', 'thoi-trang/ao-khoac', 'VietForm', 419000),
 ('TT', 'Quần jeans VietForm', 'thoi-trang/quan-jeans', 'VietForm', 449000),
 ('TT', 'Quần jogger VietForm', 'thoi-trang/quan-jogger', 'VietForm', 289000),
 ('TT', 'Giày sneaker VietForm', 'thoi-trang/giay-sneaker', 'VietForm', 499000),
 ('TT', 'Dép quai ngang VietForm', 'thoi-trang/dep', 'VietForm', 189000),
 ('TT', 'Túi đeo chéo VietForm', 'thoi-trang/tui-deo-cheo', 'VietForm', 259000),
 ('TT', 'Ba lô VietForm', 'thoi-trang/ba-lo', 'VietForm', 349000),
 ('MB', 'Bình sữa BeNha', 'me-be/binh-sua', 'BeNha', 159000),
 ('MB', 'Cốc tập uống BeNha', 'me-be/coc-tap-uong', 'BeNha', 129000),
 ('MB', 'Khăn tắm BeNha', 'me-be/khan-tam', 'BeNha', 139000),
 ('MB', 'Yếm ăn dặm BeNha', 'me-be/yem-an-dam', 'BeNha', 79000),
 ('MB', 'Bộ thìa ăn dặm BeNha', 'me-be/thia-an-dam', 'BeNha', 89000),
 ('MB', 'Hộp chia sữa BeNha', 'me-be/hop-chia-sua', 'BeNha', 99000),
 ('MB', 'Thảm chơi BeNha', 'me-be/tham-choi', 'BeNha', 329000),
 ('MB', 'Chậu tắm BeNha', 'me-be/chau-tam', 'BeNha', 249000),
 ('MB', 'Ghế ăn dặm BeNha', 'me-be/ghe-an-dam', 'BeNha', 699000),
 ('MB', 'Máy tiệt trùng bình sữa BeNha', 'me-be/may-tiet-trung', 'BeNha', 1090000)]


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
