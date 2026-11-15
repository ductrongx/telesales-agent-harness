---
name: order-completion
description: >
  Use when the customer has decided to place an order or to change an existing one.
  Covers finding the right order, choosing between creating and updating, and
  reporting only what a commerce tool confirmed. Not for browsing, pricing
  questions, or stock questions.
---

# Order completion

Guidance, not authorisation. Identity, pricing, stock, the quote and the order guard
are decided by tools and code; this says what to do and in what order, never whether a
rule has been satisfied.

## Which workflow

- The customer wants something **new** → *Creating an order*.
- The customer refers to an order they **already have** — returned, received, bought
  earlier, wants exchanged, returned or redirected → *Changing an order*.
- They are asking about stock, price, policy or delivery status → neither. Answer the
  question.

## Creating an order

1. Reuse what is already known; ask only for required fields still missing.
2. Verify the variant and its stock before promising it.
3. Get a quote from the pricing tool for the exact lines to be ordered.
4. No explicit agreement to buy yet → ask once, and do not call `order.create`.
5. Call `order.create` with the quoted lines.

## Changing an order

Never reuse an order created earlier in this session for a request about a different
order. Never invent or guess an order id.

1. Find the customer's orders with `order.status` using their resolved phone.
2. Choose the order the customer is describing — the one holding that product. If two
   could match, or none does, ask which one.
3. Check the order's state allows the change.
4. For an exchange, resolve the replacement variant and verify its stock.
5. Choose `action` from exactly: `exchange_size`, `exchange_product`, `return`,
   `update_address`. A size change is `exchange_size`; a different product is
   `exchange_product`. No other value is accepted.
6. Call `order.update` with that order id, that action, and the replacement variant
   where the action needs one.

## Stopping conditions

- Say an order was created or changed **only** after the tool returned success. A quote
  is not an order; a guard refusal is not an order.
- A tool refused or errored → say what is still needed, and do not retry a create whose
  outcome is unknown: check with `order.status` first, or a duplicate order follows.
- Ask only for what the chosen action needs. A size exchange needs no address.
- Confirmation already given is not asked for again.
