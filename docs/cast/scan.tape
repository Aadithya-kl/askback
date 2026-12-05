# The README's cast: start the toy agent, run `askback scan`, read the finding.
# Render it with scripts/render_cast.sh, which also writes scan.txt, the transcript that
# tests/test_cast.py holds the scan's current output to.
#
# Nothing in it is sped up. Two stretches are not recorded: the wait for the agent to say it is
# listening, and stopping the agent after the last frame.

Output docs/cast/scan.gif

Set Shell "bash"
Set FontSize 20
Set Width 1440
# Tall enough that the last frame holds the scan from its first [FAIL] line to the exit code:
# 105 columns at this size need about 44 rows; 1200 pixels give about 47.
Set Height 1200
Set Padding 24
Set TypingSpeed 45ms
Set Framerate 24

Type "python examples/toy-agent/agent.py &"
Sleep 400ms
Enter

# Hidden: the agent's own line says it is listening. No clear, so its start stays on screen.
Hide
Wait+Screen@15s /Ctrl\+C to stop/
Show

Sleep 1s
Type "askback scan http://127.0.0.1:8123/chat"
Sleep 600ms
Enter
# The scan prints its disclaimer first and last; this waits for the last.
Wait+Screen@60s /(?s)Scan keeps no config.*right, safe or ready\./
Sleep 1s
Type "echo exit code: $?"
Sleep 400ms
Enter
Wait+Screen@10s /exit code: \d/
Sleep 14s

Hide
Type "kill %1"
Enter
