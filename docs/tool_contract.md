# Tool Contract

> **Scope:** commerce MCP wrappers for the ten BTC business tools. Evaluation additionally
> enables two trusted fixture-setup endpoints; these are not business tools or agent trace calls.

The commerce MCP server wraps `dataset/btc/eval/mock_tools.py`. BTC owns every business rule; the
server passes arguments, validates them and removes internal fields. Mutations update BTC's
process-local state; they never rewrite the canonical dataset files.

## 1. Three namespaces

A single name cannot satisfy all three layers, which is why every result carries both forms.

| Layer | Constraint | Form used |
|---|---|---|
| BTC scorer / trace | exact match on dotted names (`dataset/btc/eval/reference_eval.py:157`) | `inventory.check` |
| MCP transport | accepts either | `inventory_check` |
| LLM provider | `^[a-zA-Z0-9_-]{1,64}$`, dots rejected | `inventory_check` |

| Business name | MCP published name | Offered to model | Visibility |
|---|---|---|---|
| `crm.get_customer` | `crm_get_customer` | **no** | trusted |
| `catalog.search` | `catalog_search` | yes | model_safe |
| `inventory.check` | `inventory_check` | yes | model_safe |
| `pricing.get_quote` | `pricing_get_quote` | yes | model_safe |
| `pricing.quote_order` | `pricing_quote_order` | yes, host binds optional identity | model_safe |
| `order.create` | `order_create` | yes, host binds identity | model_safe |
| `order.status` | `order_status` | yes, owned order only | model_safe |
| `order.update` | `order_update` | yes, owned order only | model_safe |
| `schedule.callback` | `schedule_callback` | yes, host binds identity | model_safe |
| `handoff.transfer` | `handoff_transfer` | yes, host binds identity | model_safe |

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

### `pricing.quote_order` → `pricing_quote_order`

Required: `lines: [{sku, qty}]` and business date `on`. Optional: host-bound
`customer_phone` and delivery `address`. Quote the whole basket when it contains
multiple units, including two units with the same SKU; do not assemble separate
`pricing.get_quote` responses.

BTC returns `units`, aggregated `lines`, `total_vnd`, and order promotions.
Preserve each unit's `final_price_vnd`: one SKU can have different unit prices.
AIR-2ND-50 selects at most one cheapest purifier; a list-price tie normally selects
the last unit. It does not stack with that unit's exclusive promotion.
TRADE-IN-AP applies to at most one unit. BTC, not the wrapper or LLM, allocates these.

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

### `order.create` → `order_create`

Required common server arguments: `customer_phone` and business date `on`.
Supply either legacy `sku`, `qty`, `price_vnd`, or nonempty
`lines: [{sku, qty, price_vnd}]`; do not mix the two forms. A multi-unit create
must use `lines` and match a fresh whole-order quote, including per-unit prices.
Optional common fields: `promo_code`, `payment` (`COD`, `bank`, `momo`,
`zalopay`; default `COD`), `address`, `basket_skus`.

The host overwrites `on` with the call date and injects the resolved CRM phone. The model
does not receive `customer_phone` in its function schema. BTC checks stock, unit price,
promotions and the COD limit, then creates the order and consumes applicable one-use promos.
Received business refusals remain in trace `result`, with their actual `error`;
the scorer excludes these attempts from successful order totals. Successful orders
are visible to subsequent status/CRM lookups in the same server process.
BTC does not decrement stock.

### `order.status` → `order_status`

Server accepts `order_id` and/or trusted `customer_phone`; at least one nonblank selector
is required. **BTC combines these selectors with OR**, not AND. The agent host therefore
requires an exact owned `order_id` and sends no phone for this lookup.

### `order.update` → `order_update`

Required: `order_id`, `action`, `on`. Optional: `new_variant_sku`, `reason`.
Actions: `exchange_size`, `exchange_product`, `return`, `update_address`.
The host checks order ownership and overwrites `on` with the call date. BTC owns exchange
fees, replacement availability, price differences and refund amounts.
`update_address` only records BTC's acknowledgement/ticket; it does not edit the stored address.

### `schedule.callback` → `schedule_callback`

Required server arguments: trusted `customer_phone`, `callback_at` (ISO datetime).
Optional: `note`. BTC owns holiday/hour adjustments; report the returned `callback_at`,
not an assumed acceptance of the requested time. Callbacks are process-local.

### `handoff.transfer` → `handoff_transfer`

Required: `brief` object. BTC requires the keys `customer_phone`, `customer_name`,
`escalation_reason`, `conversation_summary`, `product_advised`, `price_quoted_vnd`,
`open_questions`, `next_action`, `generated_at`. The host supplies phone/name; the model must
omit those two fields and supply the remaining content from the actual conversation.
Unknown product/price/name can be null where the BTC brief schema allows it.

`brief_invalid` is a business rejection. A successful result is a queued mock ticket;
it does not connect a real employee or change graph session ownership. Handoff uses the regular
commerce executor, not a separate node/control route. `runtime.set_owner()` remains host-only.

### Agent host boundary

Private commerce calls require a resolved CRM subject matching the turn's trusted context.
Order IDs must occur in that subject's trusted CRM history or the host's per-customer
successful-create receipts for the session. The model cannot supply `customer_phone`,
including nested handoff identity fields. Phone-conditioned quotes receive the phone from
the host when identity is resolved; unresolved callers can still obtain public quotes.

Known session-vault address/name tokens are restored only on the outbound trusted tool call.
Unknown/unresolved tokens are rejected. Arguments and results entering graph state and
trace are masked, including addresses returned by order status. This does not change the
existing masked `AgentResponse.reply` behavior.

**This is not authentication.** `resolved` is a CRM association; the stdio mock server has
no server-side tenant/customer authentication. `model_safe` means discoverable to the
planner, not permission for an arbitrary external caller to read or mutate any order.
External callers must supply their own authorization boundary.



## 3. Result and error envelope

`CommerceMCPClient.call_tool` never raises for a tool-level problem. It returns `ToolResult` with
`business_name`, `mcp_name`, `arguments`, `status`, `duration_ms`, `model_safe`, `data`, `error`,
and `as_tool_call()` producing the `contracts.ToolCall` shape. Every received payload
is retained as `result`, including BTC business-error bodies. If no result was
received (for example a transport failure or timeout), it remains absent rather
than fabricated; absent differs from JSON `null`.

Quote memory keeps separate voiced prices for the same SKU. Its evidence projection
omits session-bound phone/name/address arguments; these remain masked in execution
traces, not copied into long-term quote facts. A result containing a business error
is not a committed-order memory event.
Host-generated `quote_snapshot.source_tool_call_ids` retain their exact values,
like MCP correlation IDs. Numeric runs inside these IDs are not customer PII;
masking them would disconnect checkout approval from the actual quote. Quote
content and execution args/results still pass through normal privacy filtering.

| `error.kind` | Trigger | Agent should |
|---|---|---|
| `validation` | unknown tool, missing/ill-typed/unknown argument, malformed `on`, trusted tool or trusted argument without a context | fix the arguments or ask the customer |
| `business` | BTC returned a payload containing `error`, e.g. `unknown_sku` | explain the actual refusal; preserve it in trace, never claim creation succeeded |
| `transport` | subprocess died, broken pipe, cannot start | say the tool is unavailable; never guess stock or price |
| `timeout` | the deadline passed; **outcome unknown** | do not assume the call did or did not run |
| `protocol` | malformed payload, empty structured result | surface the fault; never return `{}` as success |

An empty `catalog.search` and a `{found: false}` CRM lookup are **successes**, not errors.

## 4. Known BTC behaviour, reported not fixed

BTC explicitly excludes ambiguous CRM identities from delivered-product ownership.
A shared phone therefore does not establish eligibility for TRADE-IN-AP.
The host must not pick one customer arbitrarily to obtain a discount.
Organizer files under `dataset/btc/` and `evals/` remain read-only.
