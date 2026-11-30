---
description: Show the honest experiment ledger for this project (every verdict, failures included) and check its integrity
---

1. If `hr` is not on PATH, use `uvx --from git+https://github.com/coalfire-create/honest-autoresearch hr` (or `pip install git+https://github.com/coalfire-create/honest-autoresearch`).
2. Run `hr verify`, then `hr report`.
3. Show the table as printed, including NOT_SUPPORTED and INCONCLUSIVE plans and the gate count line. If the chain is broken or a registered file changed, say so first.
4. If there is no `.honest/` folder yet, explain in two sentences how to start (`hr init`, edit plan.toml, `hr register plan.toml`) and offer to write a plan for the experiment the user is working on.
