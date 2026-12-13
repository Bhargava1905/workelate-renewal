# Renewal | The 5 p.m. decision

Replay Leena Das’s Pune night-shift renewal as it looked at any moment on the case date. The briefing shows whether the buses are held, who owns the follow-up, the simulated time remaining, whether pricing is approved, and what action Leena should review. Below it are the cost breakdown, source excerpts, rejected records, and simulated action previews. The same Python engine writes the official checker JSON Lines.

## Launch the local demo

Open PowerShell in the project folder or in the root of the extracted submission ZIP. Use Python 3.9 or later. There are no packages to install.

```powershell
python -B -m renewal demo
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) in a desktop browser. The pilot opens at **4:12 p.m. IST** with **48 minutes** until the booking cutoff. Enter a time such as **16:28**, **16:39**, or **16:47**, then select **Evaluate**. Enter **16:24** and select **Run duplicate check** to compare one reminder preview before and after replaying the handoff twice. Press **Ctrl+C** in the launching terminal to stop the server. Pass `--port 8001` if port 8000 is occupied.

To replay the rollout, launch with `--input WorkElate-Both-Participants/Renewal/data/10000/renewal`. To open another case, supply `--question QUESTION_ID` for a question in that folder. The server binds to loopback and loads a single read-only snapshot per launch. Reload a changed folder by restarting the demo. All actions shown are previews.

## Reproduce the checker outputs

```powershell
python -B -m renewal run --input WorkElate-Both-Participants/Renewal/data/1000/renewal --output pilot.jsonl
python -B -m renewal run --input WorkElate-Both-Participants/Renewal/data/10000/renewal --output rollout.jsonl

python -B WorkElate-Both-Participants/Renewal/check.py renewal 1000 pilot.jsonl
python -B WorkElate-Both-Participants/Renewal/check.py renewal 10000 rollout.jsonl
```

For a fresh dataset, use `python -B -m renewal run --input INPUT_FOLDER --output answers.jsonl`. The folder must contain the Renewal input JSONL files, including `questions.jsonl`. The engine reads the source records. The supplied checker alone reads `checks.jsonl`. Run `python -B -m unittest discover -s tests -v` for the decision, visibility, custom clock, duplicate replay, benchmark rollback, and loopback HTTP tests.

## Use the terminal instead

```powershell
python -B -m renewal explain --question x29e267e6f08b --at 2026-12-14T16:39+05:30
python -B -m renewal duplicate
```

The browser uses `GET /api/replay` with optional ISO-offset `at` and earlier `compare_to` parameters. `GET /api/duplicate` checks the replay at the displayed clock time. The browser can request times on the selected case date. The CLI keeps the trusted viewer, organization, task, and time supplied by each batch question.

## How it works

- The Python standard library imports one input company into an in-memory SQLite snapshot. The snapshot is read-only after import. UTC microseconds preserve exact time comparisons. Display times use IST.
- The engine checks room access first. Agreement terms drive the price and hold paths independently. Each path selects records by scope, times, and the guide’s rules. Action and reminder proposals depend on those two paths and the recorded ledger.
- The replay view adds evidence excerpts and a financial breakdown outside the checker schema. The fleet-only rate compares the quote’s annualised fleet charge to the current contracted annual cost. Mandatory dispatch changes the recurring rate, while mobilisation is charged once in year one.
- The replay view filters evidence by organization, room, viewer, and selected time. It withholds inaccessible or withdrawn attachments and uses the hold instruction from a qualifying delivery as booking evidence, even if an attached quote later expires. Reminder and draft actions stay in preview, and the recorded ledger remains read-only.
- Source resolution uses structured IDs, timestamps, and the guide’s typed rules. There are no external dependencies, model calls, credentials, or live mail integrations.

## Reproduce the performance measurements

```powershell
$renewalData = 'WorkElate-Both-Participants/Renewal/data'
python -B -m renewal.benchmark --input "$renewalData/1000/renewal" --reference pilot.jsonl --question x6f6af0e1c895 --baseline
python -B -m renewal.benchmark --input "$renewalData/1000/renewal" --reference pilot.jsonl --question x6f6af0e1c895
python -B -m renewal.benchmark --input "$renewalData/10000/renewal" --reference rollout.jsonl --question xa9d953a0eb89 --baseline
python -B -m renewal.benchmark --input "$renewalData/10000/renewal" --reference rollout.jsonl --question xa9d953a0eb89
```

Both strategies measure a complete batch and a reload after one quote withdrawal. The indexed run also times an isolated one-row SQLite update plus re-evaluation, compares the result with the full reload, and rolls back each trial. The browser and CLI keep their read-only snapshot behavior. Restart the demo to replay edited source files.

The submission ZIP contains the Renewal source, tests, outputs, and the original Renewal data and checker. The [submission note](SUBMISSION.md) contains the benchmarks and the 4:12–5:01 walkthrough. The [participant guide](WorkElate-Both-Participants/Renewal/GUIDE.md) defines the scoring rules.
