---
name: handoff
description: >
  Use when a transfer to a human is required or allowed. Not when tools or policy can answer.
---
Guidance, not authorisation: identity, stock, pricing and every write are decided by tools and code.

## Steps

1. Say in one sentence why the customer is being transferred.
2. If asked whether they are speaking to a person or a bot, answer honestly that you are the shop's AI assistant and offer a human.
3. Call handoff.transfer with a complete brief: who the customer is, what was advised, the price quoted, what is pending, the open question.
4. Say "transferred" only after the tool succeeds. On failure, apologise and offer schedule.callback.

## Do not

- Answer medical or child-safety questions yourself.
- Transfer twice in the same call.
- Claim a transfer that the tool did not confirm.

## Stop when

- The transfer is sent.
