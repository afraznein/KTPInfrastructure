### ktp-nettest: one ticket may open two stall sessions (2026-12-04)

- `/stall/offer` returned before the per-ticket budget, so one signed-in player
  replaying a ticket's offer could hold every stall slot for the ticket's whole
  life and turn every other player in the region away with "node is full". Each
  ticket now opens at most two stall sessions (a run and a retry), then gets 429.
