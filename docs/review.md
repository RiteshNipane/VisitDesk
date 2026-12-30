# Technical walkthrough

**Opening.** A repair company has ten appointments tomorrow. A locked home wastes a technician’s time. VisitDesk asks customers to confirm, collects visit details, offers alternatives when a time is full and gives released appointments to the waiting list.

## A 20-minute review plan

| Time | What to demonstrate |
| --- | --- |
| 0–3 min | Run the ten calls. Explain the difference between a reserved time and a dispatchable visit. |
| 3–7 min | Use C10 on a fresh day. Show the Hindi message, validated extraction and chosen time. Open the graph, state and conditional edges. |
| 7–10 min | Compare the inspection fee with an unknown total repair cost. Show the retrieved passage and explain when the model must abstain. |
| 10–14 min | Run the batch again on a fresh day. Continue C05 with 17:00. Show the moved visit, standby promotion and SQL uniqueness constraint. |
| 14–17 min | Open both database queries, the saved document and the delivery retry test. Explain what happens if MongoDB is down. |
| 17–20 min | Show the two traces. Explain why the conflict was rejected and how the booking-platform API would handle a retry. |

## Questions worth rehearsing

**Why a graph?** A cancellation skips extraction. A question goes through retrieval. Hazards go directly to a human. Named edges make those paths testable, and the saved event provides the next turn’s context.

**Why keep the model out of scheduling?** It can interpret an informal time, but availability can change while it is thinking. The transaction rechecks capacity and the database prevents duplicate bookings.

**What happens when two people request the last slot?** Both can finish extraction. The first transaction locks the campaign and takes the free time. The second sees an updated calendar and offers another time or requests human help. The original appointment is preserved.

**How does retrieval prevent a made-up price?** The service guide has an inspection fee and selected service prices. The retrieval step requires one relevant source. A model response must contain a quote from it. The displayed price comes directly from the approved text. The full repair price remains unknown.

**Why PostgreSQL and MongoDB?** Scheduling needs transactional changes and uniqueness. Conversation records contain changing nested fields. The SQL outbox lets an interrupted MongoDB delivery be retried without rebooking a customer.

**What did testing change?** The local model misread a standalone 17:00 reply as unavailability. A deterministic time-only parser now handles that message. The slot-conflict follow-up test verifies the earlier landmark and problem survive.

**What would you improve in production?** Use shared consent records, verify provider webhooks, build an operator resolution workflow and schedule retries independently of the web request. Evaluate the extractor on more Hindi and mixed-language replies. Measure field accuracy, missed hazards and incorrect handoffs.
