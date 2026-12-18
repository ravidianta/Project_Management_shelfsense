# Test images

Try them: Dashboard -> "+ Start new scan" -> AI shelf scan -> shelf "Mixed grocery bay (M1)" -> pick a photo from `shelves/`.
`results/` shows what the AI found on each one (boxes: blue = AI, green = reference photo match, grey = product not in the catalogue, red = misplaced).

## shelves/
| File | What it is | What the scan finds |
|---|---|---|
| `generated_6rows_full.png` | **Best demo.** AI-generated (ChatGPT) shelf that follows the planogram exactly | All 24 slots OK, status In stock, no alerts. |
| `generated_6rows_empty.png` | Every item removed | Status Empty, all 24 slots empty, critical alert. |
| `generated_6rows_half.png` | About half of each section kept | Status Low (65/104 facings); boxes/cans/milk sections show Low, fruit stays OK (piles still look full). |
| `generated_6rows_20pct.png` | About 1 item per section kept | Status Low (37/112 = 33%: one item out of three is a third, not 20%); 18 slots Low, 1 Empty. Remove more for an Empty status. |
| `generated_6rows_random1/2/3.png` | Random amount kept per section (0 to full) | Low; every fully emptied section is found as Empty (checked against the images: 8, 6 and 3 empty slots). |
| `generated_6rows_empty_and_misplaced.png` | Same image, edited: water bottles and one milk slot removed (grey), apples put in the first orange and first banana slots | Empty: row 3 slots 3-4, row 4 slot 4. Misplaced: row 5 slot 1, row 6 slot 1 (apples). Low stock alert + misplaced alert. |
| `mixed_shelf_6rows_demo.jpg` | 6-row demo shelf (collage of the real photos below, one board per planogram row). Rows 1-3 only have coffee bags because no free photos of the other items were available. | Rows 5-6 (orange, apple, banana): all slots OK. Rows 2-3: empty (correct). Coffee bags and milk are mislabelled as "cereal box" -> misplaced. |
| `mixed_shelf_6rows_gaps_and_misplaced.jpg` | Same shelf with gaps and apples in the first banana slot | Finds the empty orange slot, the empty milk slot and the apples in the first banana slot (misplaced). A banana slot with one bunch still counts as OK, because the model sees 2 bananas in it. |
| `real_supermarket_shelf.jpg` | Real supermarket coffee aisle | ~139 products found; product names are mostly wrong (it's a coffee aisle, not your catalogue) but every facing and gap is found. |

## items/
One real photo per item where a free photo was available: `banana`, `apple`, `orange`, `milk_carton`, `coffee_bag`.
**Missing (take your own photos):** `pringles`, `water_bottle`, `soda_can`, `cereal_box`, `chips_bag`.

## Mixed grocery bay planogram (6 rows x 4 slots, row 1 = top)
| Row | Slot 1 | Slot 2 | Slot 3 | Slot 4 |
|---|---|---|---|---|
| 1 | cereal_box | cereal_box | coffee_bag | coffee_bag |
| 2 | pringles | pringles | chips_bag | chips_bag |
| 3 | soda_can | soda_can | water_bottle | water_bottle |
| 4 | milk_carton | milk_carton | milk_carton | milk_carton |
| 5 | orange | orange | apple | apple |
| 6 | banana | banana | banana | banana |

## Reference photos used for the generated shelf
`refs/` holds 2 crops per packaged item (cereal_box, coffee_bag, pringles, chips_bag, soda_can, water_bottle, milk_carton) from `generated_6rows_full.png`. Without them the AI alone calls the chip cans "soda can", the water bottles "unknown", lone cereal boxes "coffee bag", and sees the potatoes printed on the chips bags as apples. With them every variant scans with no false misplaced alerts. Fruit uses the AI only. They were cut from the same image, so this is a best case; for your real photos, replace them with photos of your own items.

## Known weakness
The model mixes up look-alike packaging (coffee bag / milk carton / cereal box all come out as "cereal box"). Changing the text description didn't fix it. Fix: put 2-3 close-up photos of your own coffee bag and milk carton in `refs/coffee_bag/` and `refs/milk_carton/`; reference matches override the AI label.

## Sources and licences
- Fruit and milk photos: Grocery Store Dataset, Marcus Klasson et al. (github.com/marcusklasson/GroceryStoreDataset), MIT licence.
- Supermarket shelf and coffee bags: Dense-Object-Detection, Suryansh Gupta (github.com/suryanshgupta9933/Dense-Object-Detection), MIT licence.
- The two `mixed_shelf_6rows_*` collages were made from those photos for this project.

The empty/half/20%/random variants were made by cutting items out of `generated_6rows_full.png` and filling the gap with the shelf back-panel colour.
