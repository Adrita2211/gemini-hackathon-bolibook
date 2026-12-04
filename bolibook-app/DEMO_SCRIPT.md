# BoliBook demo script (about 4 minutes)

## Setup (before recording)
1. Close any server on your PC.
2. Open the live app, sign in as owner, press `Ctrl+F5`. Badge must show `(ADK)`.
3. Click **Reset demo**.
4. On the owner page, check Rules: commission **2.5**, market fee **1**, labour **2**, advance **50**,
   overdue limit **30**.
5. Tabs in this order: **Munim**, **Owner**, **Farmer inbox**, **Gemini Enterprise** (BoliBook Arhtiya, new chat).
6. Ask the agent one question now, so it is awake for the recording.
7. Quiet room, headset if you have one. Close notifications; hide bookmarks and email addresses.

Hold the button while you speak, release, and wait for the reply to finish.

---

## 1. The problem (20 s)
**Say:** "In a grain mandi, the clerk writes shouted bids on paper and copies them later. Numbers go wrong,
farmers dispute, and risky buyers get more credit. BoliBook records each sale once, by voice."

## 2. A sale with a correction (50 s) — Munim tab
| You say to BoliBook | Show |
|---|---|
| "Lot 14, Singh Brothers, saade untaalis sau, 42 quintal" | Read-back: ₹3,950, ₹1,65,900 |
| "Nahi nahi, chaalis sau" | Rate becomes ₹4,000, amount ₹1,68,000 |
| "Haan, confirm" | Booked; Today's sales shows it |

**Narrate:** "It understands Indian number words, takes a spoken correction, and books only after I say yes.
Every check is shown in plain language."

## 3. A risky buyer (50 s) — Munim, then Owner
| Do | Show |
|---|---|
| Say "Lot 15, Garg Traders, chaalis sau, 30 quintal" | Over limit and overdue; the owner is asked |
| Owner tab: **Approve with 50% advance** | Munim announces the approval |
| Back on Munim: "Haan, confirm" | Booked for ₹1,20,000 |

**Narrate:** "Garg Traders already owes ₹4.8 lakh against a ₹5 lakh limit. Credit is checked before the grain
leaves, and a human decides."

## 4. The farmer disagrees (45 s) — Farmer, then Owner
1. Farmer inbox: on the **lot 14** message, **Reply: galat** > **Rate galat**.
2. Owner tab, Farmer disputes: correct rate **4100** > **Correct it**.
3. Farmer inbox: the new message shows ₹1,72,200. Tap **Reply: haan**.

**Narrate:** "Two-party confirmation. The ledger is recalculated and the farmer confirms the correction."

## 5. The owner asks (45 s)
| Where | Ask | Expected |
|---|---|---|
| Owner, **Hold to ask** | "Garg Traders kitna baaki hai?" | ₹6,01,200 owed, ₹1,20,000 overdue |
| Gemini Enterprise, BoliBook Arhtiya | "What was the last sale?" | Lot 15, Garg Traders, ₹1,20,000 |
| Same chat | "Which buyers are overdue more than 30 days?" | 3 buyers, ₹3.4 lakh |

**Narrate:** "The same ledger, asked by voice or in Gemini Enterprise. The owner agent can read but never change."

## 6. The owner changes a rule (40 s)
1. Owner > Rules: **Commission 3** > **Save** > confirm.
2. Munim: "Lot 6, Kaur Agro, chaalis sau, 22 quintal", then "Haan, confirm".
3. Owner > Today: commission rises by **₹2,640** (it would be ₹2,200 at 2.5%).

**Narrate:** "Rules live in a Gemini Enterprise data store. One click, no code change, and older sales keep their
original terms."

## 7. Close (20 s)
**Say:** "Two ADK agents on one ledger: Gemini Live for the clerk on Cloud Run, and Gemini Enterprise for the
owner. Next: measured accuracy in noisy yards and real WhatsApp confirmations."

---

## After recording
- Set **Commission** back to **2.5** and **Save**.

## Optional safety shot (10 s)
Say "Lot 14, Singh Brothers, chaalis sau, 42 quintal" again: it refuses because the lot is already sold.

## If something goes wrong
| Problem | Do |
|---|---|
| It mishears a number | Say "nahi nahi" and repeat. This is a good moment to show, not to cut. |
| "Disconnected - reload" | Reload the page; booked sales are kept |
| Lot already sold | **Reset demo** and restart from section 2 |
| Agent is slow in Gemini Enterprise | Wait up to a minute; ask once before recording |
| Voice fails completely | Type the same sentence in the text box and press Send, and say that you are typing |

## Claims to avoid
- No accuracy percentage: it has not been measured.
- No "half a second" latency: tests showed about 2 to 3 seconds.
- Not "one agent": there are two agents sharing one ledger.
- WhatsApp is a mock inbox, not real messaging.

## Likely judge questions
| Question | Short answer |
|---|---|
| What if it hears a number wrong? | Read-back and explicit yes; unusual rates and short quantities are asked again; the farmer can dispute. |
| Can the model book a bad sale? | No. Code refuses without passed checks, approval and confirmation. |
| Why two agents? | Different users and connections; the owner's one is read-only by design. |
| Where do rules come from? | A record in a Gemini Enterprise data store, range-checked before use. |
