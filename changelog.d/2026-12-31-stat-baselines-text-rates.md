### Season totals: stat baselines read rates stored as text

A stored match report holds MySQL decimals as text, so the kills and points per
minute in it are strings. The new `stat_baselines` aggregate read them as
numbers and raised a `TypeError`, which stopped the whole aggregate step on the
report host. They are now converted when read.
