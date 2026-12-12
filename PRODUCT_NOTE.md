\# Product note: ClaimDesk

Name: Aarya Garg



\## 1. Who I'm building for

Customer: Neha, 34, drives a Maruti Baleno to work. Last night someone hit her

rear bumper in a parking lot. She is standing next to the car with a 15% phone

battery, doesn't know whether to call the garage or the insurer, and has no idea

what a claim is worth. Her real fear is finding out the number too late.



Ops: Ritu, claims officer, 200 claims into her queue by 3pm. Most are small and

identical. Her actual problem is deciding which 5 of the 200 deserve her today.



\## 2. My bet

A form gives you a receipt. We give you a quote: the rules engine runs BEFORE

the customer submits, so she sees her estimated payout, the depreciation line by

line, and which documents are still missing, before she commits.

Where you'll see it: step 7 "Review" in the filing flow, and again on the

tracking page in plain language.



\## 3. My two screens

Customer - Review (mobile):

&#x20;  Estimated payout  \~Rs 6,750

&#x20;  Rear bumper  7,000  -50%   3,500

&#x20;  Paint        3,000  -25%   2,250

&#x20;  Labour       2,000    0%   2,000

&#x20;  deductible                -1,000

&#x20;  ---------------------------------

&#x20;  Estimated, not final. In-network garage -> fast track. Nothing missing.

&#x20;  \[ Submit claim ]



Ops - Worklist (desktop), "needs you today" above the full queue:

&#x20;  1  CL-0116  SENIOR\_REVIEW  theft, Rs 3,99,000, 26h in status  \[breach]

&#x20;  2  CL-0115  MANUAL\_REVIEW  Rs 34,500, 2d   (R8: over fast-track cap)

&#x20;  3  CL-0113  DOCS\_PENDING   3 reminders sent, auto-closes in 2d

&#x20;  ...then the full queue, filterable.



\## 4. My assumptions

\- A claim can be filed with no repair estimate; it lands in DOCS\_PENDING.

\- Rejections are never auto-sent. Ops confirms first; until then the customer

&#x20; sees a neutral "we're checking something" state, never "rejected".

\- Declining after an NCB advisory sets WITHDRAWN and preserves the NCB.

\- "Estimated payout" is never phrased as money promised until approved.



\## Plan and cuts

Level 1 first: both apps, one backend, one database, reset. Then Level 2 to 7/7

on the practice claims. If time runs out: cut the outbox tab, then the SLA

block, then the worklist down to a plain queue. Never cut the customer-to-ops

round trip.

