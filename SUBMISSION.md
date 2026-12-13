# Team submission | Are the 12 buses booked?

**Team and members** ____________________

## Reproduce the results

Python 3.9+ and its standard library. Run `python -B -m renewal run --input INPUT_FOLDER --output answers.jsonl` from the project folder. Run `python -B -m renewal demo` to replay the Pune case locally. Full setup, checker, and test commands are in the [README](README.md).

- [Pilot output](pilot.jsonl) passed **121/121 questions** and **605/605 groups**, scoring **20/20**.
- [Rollout output](rollout.jsonl) passed **1,201/1,201 questions** and **6,005/6,005 groups**, scoring **20/20**.
- **6,610/6,610 groups** passed, scoring **40/40** across the official checkers. The local judging workflow uses zero model calls and has zero external service cost.

## One decision in plain English

At **4:12 p.m. IST**, Leena asks in `x29e267e6f08b` whether anyone secured the Pune buses, what changed, and what she should do. The buses are still outstanding. **Arjun owns the follow-up and has 48 minutes until cutoff**. Leena should review the capacity-only request to the contract’s booking desk and keep his overdue reminder. The draft explicitly leaves acceptance of the revised commercial terms for a separate decision.

Signed agreement `xe0bab9171b00` establishes **₹48.00 lakh** original annual cost. Effective Rider B `xf193cf1f065f` increases current annual cost to **₹52.80 lakh**. The fleet in offer `xd45d4a1e193d`, received on letter `x644f190f879f`, costs **₹57.024 lakh** annually, or **8%** more than today. Mandatory dispatch adds **₹1,05,600** each year, bringing the recurring total to **₹58.08 lakh** and the actual recurring increase to **₹5.28 lakh (10%)**. One-time mobilisation adds **₹1.20 lakh**, giving a **₹59.28 lakh** first-year cost. Finance cleared that version and the authorized VP put it on hold.

The analyst’s “Done,” `x325ac0a4d6ce`, belongs to the cost comparison task. A delivery receipt is the evidence that resolves the actual reservation task. The bounced hold mail `xae6c6cc6e6b2`, misaddressed mail `x5b4e22c39057`, and unauthorized sender `x4c1a9cfbfebc` each fail a different booking requirement.

The browser opens at **4:12 p.m. IST**. For each step below, enter the 24-hour value in **Custom time** and select **Evaluate**. At `16:24`, also select **Run duplicate check**.

| Clock input (IST) | Walkthrough |
| --- | --- |
| `16:24` | Accepted transfer `x130512d1091d` makes Nisha the owner. Preview replacing the reminder while retaining the original ring time. |
| `16:36` | The supplier’s 4:31 email makes the new quote eligible. The previous approvals don’t apply to it. |
| `16:43` | Both officers have cleared the replacement quote. Recommend reviewing the price while capacity is still outstanding. |
| `16:48` | Delivery `x1621e74b446a` reached the desk at 4:47. Mark the hold late but valid, close the follow-up, and propose canceling the recorded reminder. |
| `17:01` | The pre-cutoff receipt still proves the temporary capacity hold. |

Try `16:28` to see that a recorded quote cannot supersede the earlier offer before a qualifying supplier email arrives. At `16:39`, Finance has signed off and the VP has yet to do so. Rewind to `16:12` to recover Arjun’s state and remove the later receipt from view. The duplicate test supplies the same accepted handoff twice in addition to its original row. It verifies **one stored handoff, one visible reminder preview before and after, and identical recorded reminder history**. Fresh-folder tests withdraw the later quote and move the delivery to exactly 5 p.m. The withdrawn quote disappears from visible evidence and a delivery at the cutoff fails.

## Performance

Windows x64, Intel Core i5-1135G7, Python 3.11.4. The scan baseline uses the same record schema and decision rules with lookup indexes disabled. The indexed entry adds scoped indexes by viewer, agreement, quote, and task. Each full run includes input loading, index construction where applicable, evaluation, serialization, and flushing the output. Peak memory is the process peak working set reported by Windows.

| People | Approach | Total seconds | Peak memory in MiB | Time after one update | Checker points |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1,000 | Scan baseline | 0.249 | 23.1 | 66.0 ms | 20/20 |
| 1,000 | Indexed | 0.110 | 23.3 | 49.5 ms | 20/20 |
| 10,000 | Scan baseline | 7.435 | 33.8 | 362.5 ms | 20/20 |
| 10,000 | Indexed | 0.883 | 35.3 | 299.2 ms | 20/20 |

The update column times one full snapshot reload plus one evaluation after withdrawing the quote selected at 4:43. The measurement excludes staging the changed input files. Both strategies reread the source snapshot and produce identical checked batch output. These batch and reload timings are single measurements on the same machine.

| People | Indexed full reload and answer | Indexed one-row update and answer |
| ---: | ---: | ---: |
| 1,000 | 49.5 ms | **1.722 ms** median |
| 10,000 | 299.2 ms | **0.940 ms** median |

The incremental column is the median of **15 trials** on an already-loaded indexed snapshot. Each trial updates one scoped quote’s `access_ends`, then reevaluates the question using the existing record indexes. It doesn’t reread JSONL. The test checks exact decision equality against the fresh reload and rolls back each trial. The measurement stops before rollback. This measures one quote-withdrawal path. The interactive replay and batch CLI continue to run against read-only snapshots.

The clock only exposes records available at the selected time and in the viewer’s room. Actions remain previews. Leena still needs to review the price and approve any real capacity request. The browser is a local demo and requires a restart to pick up edits to the source folder.

The regression suite passed **18 tests**, including the HTTP endpoints, access revocation, organisation boundaries, amended prices, wrong desk and sender, handoffs, cutoff, and duplicate replay. The archived checker and both fingerprint files retain their original SHA-256 hashes.

To reproduce the benchmark use `python -B -m renewal.benchmark --input INPUT_FOLDER --reference ANSWERS_FILE --question QUESTION_ID`, adding `--baseline` for the scan. The 4:43 benchmark questions are `x6f6af0e1c895` for the pilot and `xa9d953a0eb89` for the rollout.
