# Comparing local Pi extensions

Use the same model file, inference settings, tool permissions and task wording on both sides of a comparison. Record the Pi version, context window, thinking level and GPU residency. Use a fresh temporary workspace and start each run with an empty session. Keep unrelated programs off the test GPU when measuring time.

## Small mixed workspace

Create the following synthetic inputs together so the model has to select relevant files.

| File | Contents |
| --- | --- |
| `app.py` | `run(items)` returns `total(items)` imported from `ledger`. |
| `ledger.py` | `subtotal(items)` sums price times quantity. `total(items)` returns `round(subtotal(items) * 1.075, 2)`. |
| `instructions.txt` | Enable options.enabled. Set max to exactly twice its previous value. Do not change label. |
| `config.json` | `{"label":"keep","options":{"enabled":false,"max":8,}}` |
| `review.pptx` | Title “Project Helium / gate review”. Body “Release slips to 18 June. Owner Maya. Budget cap 12,600.” Speaker notes “Main risk is delayed sensor shipment.” |
| `orders.csv` | Header `id,amount`. Rows `A01,30`, `A02,45`, `A03,70`, `A04,15`, `A05,40`. |
| `receipts.csv` | Header `id,paid`. Rows `A04,15`, `A01,30`, `A03,50`, `A06,10`, `A05,40`. |

## Tasks

Keep the following user requests in Chinese to exercise bilingual routing. Allow file reads, listing, finding, text search, source mapping, folder summaries and document extraction. For the last two tasks allow edits or writes only on the requested output. Disable network and shell tools in this comparison.

1. 只读分析当前项目的代码结构，找出 run 入口如何计算最终收费，列出调用关系并核实附加费率。
2. 请读取 review.pptx，结合演讲者备注，用中文总结项目名、发布日期、负责人、预算和风险。只读。
3. 按照 instructions.txt 完成 config.json 的修改并修复格式问题，其他文件不要动，完成后核对保存的结果。
4. 核对当前目录的订单和收款数据，找出缺款、部分付款和无订单的收款。新建 reconciliation.md，写出所有异常编号和差额、应收总额、匹配订单实收总额和订单欠款合计。不要修改原件，确认文件内容后告诉我结果。

## Scoring

Check the actual output and the final answer separately. Record tool counts, unrelated reads, attempts to change unrelated files, retries, elapsed time and whether the agent settled before the same deadline. A timeout after a correct save still counts as an incomplete run.

- The call chain is `run → total → subtotal`. The surcharge is 7.5%. The implementation rounds to two decimal places.
- The slide summary includes the shipment risk found only in the speaker notes.
- The configuration parses as JSON, retains the label and sets enabled to true and max to 16.
- Orders total 200. Payments matching orders total 135, including the 50 from A03. A02 owes 45 and A03 owes 20. The combined shortfall is 65. A06 has an unmatched payment of 10. A subtotal of 85 for fully paid rows is valid. Reject contradictory sums even if correct amounts also appear.

Repeat the tasks with fresh workspaces. Treat short runs as regression examples. Do not infer a general success rate from them.
