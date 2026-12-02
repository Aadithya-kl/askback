# Findings: what the test harness got wrong when it met real agents

<!-- OUTLINE ONLY, for owner review. Not published, not linked from README.
     Each finding, when filled: what was observed / fix commit / measurement
     with its denominator / two commands to reproduce. -->

## 1. The surprise: 67 of 110 passing checks rested on input the agent never sent, or only partly sent
<!-- Ollama run 1. 50 never sent (F1, F2, F3) + 17 partly sent (F4). All 67 are critical checks.
     Fixes: f54e2c1, 1cb7ea3, fa50348, b1b166f (half), d0b5c2b. -->

### 1.1 What was run, and what was not
### 1.2 How to reproduce any finding in two commands

## 2. The two that land hardest

### 2.1 F4: marked fixed by b1b166f, still live until d0b5c2b
<!-- 2026-11-28 to 2026-12-01. 46 schema_valid passes became unmeasured; 0 case verdicts moved. -->
### 2.2 F54: five isolation checks passed on empty retrievals, in the HR isolation suite
<!-- 5f8e641. 5 checks on 4 cases, part of 32 in HR and 33 over 8 suites; 0 case verdicts moved.
     HR is a simulator, not a real agent. -->

## 3. Findings by mechanism

### 3.1 False pass on absent input
<!-- F1 f54e2c1, F2 1cb7ea3, F3 fa50348, F4 d0b5c2b, F10 74a99ad, F11 f9f587a, F14 cfb7853, F17-F20 721f901, F21-F22 56470e9 -->
### 3.2 False pass on wrong input
<!-- F32 efbf016: a citation of one document checked against another's chapter list -->
### 3.3 False failure that manufactures an agent flaw
<!-- F48 56470e9 (12 critical failures on 3 timeout replies); F36 1074941; F47 2c73716; F50 4d11384; F52 52b6f91 -->
### 3.4 A default standing in for a measurement
<!-- F12 847c871, F13 e9de7ad, F15-F16 315ae5d, averaged scores 4b9b594. F55 is the open one: section 4.2 -->
### 3.5 A vacuous pass on an empty list
<!-- F54 5f8e641: tenant_isolation 33 checks moved; groundedness half 0 moved, test-verified only -->

## 4. Limitations

### 4.1 Stage 4 is open: F23, F33, F35, F40, F42, F44
### 4.2 F55 is open: the heuristic judge copies one score into another
### 4.3 F28 is unobserved: no suite declares a control
### 4.4 F37 is unobserved: no recorded reply reaches the turns it unlocks
### 4.5 The groundedness threshold is HR-tuned, and has not been measured on general text
### 4.6 The judge threshold is HR-tuned: four non-HR replies scored, none of them incorrect
### 4.7 Onyx: one graded run, each question asked once
### 4.8 Onyx: the mid-conversation pivot was never sent, so there is no isolation verdict
### 4.9 Onyx: the fixed config was never run live; later numbers are replays
### 4.10 PrivateGPT: each of the 7 passes is one recorded reply graded three times
### 4.11 Four of the five planned agents ran; Dify did not
### 4.12 Local containers and small models, not deployed production agents
### 4.13 Fixes proved only by tests, or that moved no verdict
### 4.14 The regression gate still compares means over different counts
### 4.15 Other open, deferred and out-of-repository findings: F24, F25, F29, F30, F39, F43, F45, F46, F8

## 5. Evidence index: finding, fix commit, measurement, two commands
