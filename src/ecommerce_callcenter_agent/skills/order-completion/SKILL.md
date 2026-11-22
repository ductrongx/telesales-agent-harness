---
name: order-completion
description: >
  Use when the customer has decided to place an order or to change an existing one.
  Covers finding the right order, choosing between creating and updating, and
  reporting only what a commerce tool confirmed. Not for browsing, pricing
  questions, or stock questions.
---

# Order completion

Guidance, not authorisation: identity, stock, pricing and the order guard are decided
by tools and code, never whether a rule has been satisfied.

## Which workflow

- Wants something new → *Creating an order*.
- Refers to an order they already have, and wants it exchanged, returned or
  redirected → *Changing an order*.
- Asking about stock, price, policy or delivery status → neither; answer the question.

## Creating an order

1. Reuse what is known; ask only for required fields still missing.
2. Verify the variant and its stock before promising it.
3. Quote the exact lines to be ordered.
4. Not yet told to place it → read the order back once and ask; do not call `order.create`.
5. Told to place it → call `order.create` now with the quoted lines, and read the order back in the reply that confirms it.

## Changing an order

Never reuse an order created earlier in this session for a different request, and
never invent or guess an order id.

1. Find their orders with `order.status` by resolved phone. Never send phone and
   order id together: the selectors are OR-ed.
2. Pick the order holding that product. If two could match, or none does, ask which.
3. Check its state allows the change.
4. For an exchange, resolve the replacement variant and verify stock.
5. Set `action` to exactly one of `exchange_size`, `exchange_product`, `return`,
   `update_address` -- a size change is `exchange_size`, a different product is
   `exchange_product`, and nothing else is accepted.
6. Call `order.update` with that id, action and variant.

## Stopping conditions

- Say an order was created or changed only after the tool returned success. A quote is
  not an order; a guard refusal is not an order.
- On refusal or error, say what is still needed. Never retry a create of unknown
  outcome: check `order.status` first, or a duplicate follows.
- Ask only what the action needs; a size exchange needs no address.
- Confirmation already given is not asked for again.
