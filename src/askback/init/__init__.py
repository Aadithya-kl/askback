"""`askback init <url>`: a config written from a probe, with every guess marked as one.

Three parts, kept apart so the guessing can be tested without a network: `infer` reads recorded
replies and says what it would guess and why; the prober sends the requests; the writer turns
both into a config file. A guess is either needed to run at all, and then named under
`agent.unconfirmed` so that no run resting on it can pass, or optional, and then commented out.
"""
