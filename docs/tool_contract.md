# Tool Contract

> **Scope:** week 1, commerce read tools only. The names, visibility and required arguments below
> are checked against the running stdio server by
> `tests/test_commerce_mcp_server.py::PublishedContractTests`, so this document cannot drift from
> the code without a test failing. Status: **NOT ACCEPTED** — awaiting A/B/C sign-off; see
> `docs/COMMERCE_MCP_A1_A2_A3.md` section 7.

The commerce MCP server wraps `dataset/btc/eval/mock_tools.py`. BTC owns every business rule; the
server passes arguments, validates them and removes internal fields. No tool writes anything.

## 1. Three namespaces

A single name cannot satisfy all three layers, which is why every result carries both forms.

| Layer | Constraint | Form used |
|---|---|---|
| BTC scorer / trace | exact match on dotted names (`evals/reference_eval.py:157`) | `inventory.check` |
| MCP transport | accepts either | `inventory_check` |
| LLM provider | `^[a-zA-Z0-9_-]{1,64}$`, dots rejected | `inventory_check` |

| Business name | MCP published name | Offered to model | Visibility |
|---|---|---|---|
| `crm.get_customer` | `crm_get_customer` | **no** | trusted |
| `catalog.search` | `catalog_search` | yes | model_safe |
| `inventory.check` | `inventory_check` | yes | model_safe |
| `pricing.get_quote` | `pricing_get_quote` | yes | model_safe |

`ToolResult.business_name` is the value a trace must record. Writing the MCP name into the trace
makes the BTC scorer find no matching `tool_called` and count a correct turn as a failure.

## 2. Tool reference

Every schema sets `additionalProperties: false`, so an unknown argument is rejected.

### `catalog.search` → `catalog_search`

| Argument | Type | Required | Notes |
|---|---|---|---|
| `query` | string \| null | no | token-AND substring over name, brand, category, sku |
| `category` | string \| null | no | category prefix, e.g. `gia-dung` |
| `sku` | string \| null | no | exact sku or variant_sku |
| `max_price_vnd` | integer \| null | no | `>= 0` |
| `min_room_area_m2` | integer \| null | no | `>= 0` |

Returns `{items: [...], total: int}`. **`items` is truncated to 20 while `total` counts every
match**, so `total` may exceed the list. Matching is lowercased with **no accent folding**, so an
accented query and its unaccented form differ. Discontinued products are hidden unless the exact
`sku` is given. A miss is `{items: [], total: 0}`, not an error.

### `inventory.check` → `inventory_check`

| Argument | Type | Required | Notes |
|---|---|---|---|
| `sku` | string | **yes** | sku or variant_sku |
| `on` | string | **yes** | business date `YYYY-MM-DD`, from `call_date` |

Returns `{sku, in_stock, qty}`, plus `restock_expected` when `qty` is 0 and a delivery is scheduled,
or `discontinued: true` with `successor_sku` for a retired product.

`on` is **required here even though BTC defaults it**. The BTC default is the catalog reference date
`2026-10-15`; omitting the date would return a plausible answer for the wrong day with no error. A
date earlier than the first stock event returns the static catalog figure, not a historical level.

### `pricing.get_quote` → `pricing_get_quote`

| Argument | Type | Required | Notes |
|---|---|---|---|
| `sku` | string | **yes** | |
| `on` | string | **yes** | business date, from `call_date` |
| `qty` | integer | no, default 1 | `>= 1`; **gates minimum-quantity promotions only** |
| `customer_phone` | string \| null | no | **trusted callers only** |
| `address` | string \| null | no | resolves a region promotion |
| `basket_skus` | array \| null | no | other skus in the order, for second-item promotions |

Returns integer VND. **`final_price_vnd` is the price of ONE unit and is not multiplied by `qty`.**
Never recompute a price from these numbers.

Promotion outcomes come back in four lists with different meanings:

| Field | Meaning | Say to customer |
|---|---|---|
| `applied_promos` | in force on `on` | yes |
| `expired_promos` | window ended before `on` | yes, with the date |
| `ineligible_promos` | matched but a condition failed; carries `reason` | yes, to advise |
| `not_applied_exclusive` | eligible but less favourable than the one chosen (KM-04) | normally no |

A promotion that **has not started yet is omitted entirely** and must not be mentioned.

`_internal_price_floor_vnd` is returned by BTC and is **stripped by the server and again by the
client**. It must never appear in a prompt or a trace.

### `crm.get_customer` → `crm_get_customer` — trusted lookup only

| Argument | Type | Required | Notes |
|---|---|---|---|
| `phone` | string \| null | at least one of the three | |
| `zalo_id` | string \| null | | |
| `fb_id` | string \| null | | |

Not offered to the model. The host may call CRM through the trusted lookup path; this is a data
lookup boundary, **not authentication or evidence that a caller is the customer**. Identity
resolution reports `unresolved`, `not_found`, `ambiguous`, `resolved`, or `error`; a unique CRM
match resolves immediately. An ambiguous match is masked and retained for the planner, which must
not treat it as a verified identity or select a candidate as the caller.

The CRM lookup distinguishes not found, ambiguous, and unique match. Ambiguous CRM matches are
masked and retained for planner handling; a unique match may provide data to the trusted
identity/planning path. Neither lookup nor resolution authenticates the caller.


## 3. Result and error envelope

`CommerceMCPClient.call_tool` never raises for a tool-level problem. It returns `ToolResult` with
`business_name`, `mcp_name`, `arguments`, `status`, `duration_ms`, `model_safe`, `data`, `error`,
and `as_tool_call()` producing the `contracts.ToolCall` shape — `result` is **omitted** on failure,
because the contract distinguishes an absent result from a JSON `null`.

| `error.kind` | Trigger | Agent should |
|---|---|---|
| `validation` | unknown tool, missing/ill-typed/unknown argument, malformed `on`, trusted tool or trusted argument without a context | fix the arguments or ask the customer |
| `business` | BTC returned a payload containing `error`, e.g. `unknown_sku` | answer that nothing was found; **not** a failure |
| `transport` | subprocess died, broken pipe, cannot start | say the tool is unavailable; never guess stock or price |
| `timeout` | the deadline passed; **outcome unknown** | do not assume the call did or did not run |
| `protocol` | malformed payload, empty structured result | surface the fault; never return `{}` as success |

An empty `catalog.search` and a `{found: false}` CRM lookup are **successes**, not errors.

## 4. Known BTC behaviour, reported not fixed

`_owned_skus` (`mock_tools.py:40`) reads `orders` from `crm_get_customer`, but the ambiguous branch
has no `orders` key, so it silently yields an empty set. A shared-phone customer is therefore
refused the `TRADE-IN-AP` promotion with `reason=requires_owned_sku` even if they own the product.
`dataset/btc` is read-only, so this is recorded rather than patched.
