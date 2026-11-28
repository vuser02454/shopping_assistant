# Error analysis — element-detection/element-detector-v1

Klarna test split, 11782 pages from merchants never seen in training.

| Class | AP@0.5 | Top-1 hit | False-positive rate (class not labelled) |
|---|---|---|---|
| PRODUCT_NAME | 0.7719 | 0.7629 | 0.6136 (n=44) |
| PRODUCT_PRICE | 0.535 | 0.5532 | 0.2556 (n=90) |
| PRODUCT_IMAGE | 0.7915 | 0.8566 | 0.8354 (n=1981) |
| ADD_TO_CART_BUTTON | 0.7708 | 0.7706 | 0.176 (n=125) |
| CART_ICON | 0.4837 | 0.5062 | 0.4923 (n=979) |

## Top-1 hit rate by market (95% Wilson CI)

- AT: 0.6602 [0.6327, 0.6866] over 1183 boxes
- DE: 0.6867 [0.6796, 0.6938] over 16210 boxes
- FI: 0.7022 [0.6904, 0.7137] over 5920 boxes
- GB: 0.7161 [0.7085, 0.7234] over 14087 boxes
- NL: 0.6687 [0.5926, 0.737] over 160 boxes
- NO: 0.6571 [0.6227, 0.6899] over 764 boxes
- SE: 0.6641 [0.6506, 0.6772] over 4846 boxes
- US: 0.6613 [0.653, 0.6696] over 12531 boxes

## Confusions between classes (truth → predicted, IoU ≥ 0.5)

- PRODUCT_NAME → PRODUCT_PRICE: 2
- PRODUCT_NAME → PRODUCT_IMAGE: 29
- PRODUCT_NAME → ADD_TO_CART_BUTTON: 2
- PRODUCT_NAME → MISSED: 2574
- PRODUCT_PRICE → PRODUCT_NAME: 2
- PRODUCT_PRICE → PRODUCT_IMAGE: 1
- PRODUCT_PRICE → ADD_TO_CART_BUTTON: 16
- PRODUCT_PRICE → MISSED: 4908
- PRODUCT_IMAGE → PRODUCT_NAME: 1
- PRODUCT_IMAGE → PRODUCT_PRICE: 4
- PRODUCT_IMAGE → MISSED: 1277
- ADD_TO_CART_BUTTON → PRODUCT_PRICE: 2
- ADD_TO_CART_BUTTON → CART_ICON: 6
- ADD_TO_CART_BUTTON → MISSED: 2544
- CART_ICON → PRODUCT_NAME: 1
- CART_ICON → PRODUCT_IMAGE: 2
- CART_ICON → ADD_TO_CART_BUTTON: 22
- CART_ICON → MISSED: 5189
- BACKGROUND → PRODUCT_NAME: 2644
- BACKGROUND → PRODUCT_PRICE: 4231
- BACKGROUND → PRODUCT_IMAGE: 3031
- BACKGROUND → ADD_TO_CART_BUTTON: 2345
- BACKGROUND → CART_ICON: 4075

## Most confident misses (best box of the right class scored high but missed the truth)

- `test/FI/www.petsfriendsshop.com/14781` CART_ICON: score 1.00, IoU 0.0
- `test/FI/www.petsfriendsshop.com/14759` CART_ICON: score 1.00, IoU 0.0
- `test/FI/www.petsfriendsshop.com/13289` CART_ICON: score 0.99, IoU 0.0
- `test/FI/www.petsfriendsshop.com/13371` CART_ICON: score 0.99, IoU 0.0
- `test/DE/www.jemidi24.de/10962` CART_ICON: score 0.99, IoU 0.48
- `test/AT/www.visunext.at/8452` CART_ICON: score 0.99, IoU 0.0
- `test/SE/www.kabelbutiken.com/688` CART_ICON: score 0.99, IoU 0.44
- `test/DE/www.jemidi24.de/12289` CART_ICON: score 0.99, IoU 0.46
- `test/DE/www.jemidi24.de/10593` CART_ICON: score 0.99, IoU 0.48
- `test/DE/www.jemidi24.de/11136` CART_ICON: score 0.99, IoU 0.45
- `test/GB/www.jackjones.com/6447` ADD_TO_CART_BUTTON: score 0.99, IoU 0.0
- `test/NO/platekompaniet.no/7868` CART_ICON: score 0.99, IoU 0.08
- `test/SE/www.kabelbutiken.com/34` CART_ICON: score 0.99, IoU 0.41
- `test/NO/platekompaniet.no/9358` CART_ICON: score 0.99, IoU 0.08
- `test/GB/www.pib-home.co.uk/14644` ADD_TO_CART_BUTTON: score 0.99, IoU 0.0
- `test/NO/platekompaniet.no/7966` CART_ICON: score 0.99, IoU 0.0
- `test/NO/platekompaniet.no/8016` CART_ICON: score 0.99, IoU 0.08
- `test/US/hoosierhillfarm.com/12132` PRODUCT_NAME: score 0.99, IoU 0.0
- `test/NO/platekompaniet.no/7586` CART_ICON: score 0.99, IoU 0.08
- `test/GB/www.cosychocolate.co.uk/15417` CART_ICON: score 0.99, IoU 0.36
- `test/FI/www.petsfriendsshop.com/14719` CART_ICON: score 0.99, IoU 0.0
- `test/US/hoosierhillfarm.com/11673` PRODUCT_NAME: score 0.99, IoU 0.28
- `test/DE/kokopiecoco.com/2310` PRODUCT_NAME: score 0.99, IoU 0.0
- `test/SE/www.kabelbutiken.com/8582` CART_ICON: score 0.99, IoU 0.44
- `test/FI/www.merittabra.fi/14336` CART_ICON: score 0.99, IoU 0.48

Known label noise: WTL boxes are the labelled DOM node's layout box; a few are offset by ~10 px or
cover a wrapper element (e.g. the whole image carousel), which lowers IoU without the detection being wrong.
