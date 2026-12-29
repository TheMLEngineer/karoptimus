"""The words of the card that asks for a report by hand and for a star. Knows no Flet.

Each of them has to be true: nothing is sent, and the receipt names what the file holds.
"""

from karoptimus.engine import diagnostics

FILE = "karoptimus-hardware-report.zip"
ASK = "Help make your hardware official"
BAR = f"{diagnostics.MACHINES} of {diagnostics.MACHINES_WANTED} machines calibrated"
PASSED = "Your machine just passed{}—free, zero cloud, zero tracking."
ANSWERED = "That answer came from your own machine—free, zero cloud, zero tracking."
WHY = "Help build the world's first open hardware-trust standard."
BY_HAND, STAR = "Share Scrubbed Report (By Hand)", "★ Star on GitHub"
RECEIPT = "Chip, speeds & temperatures. No names, no paths, no serial numbers · Nothing sent automatically"
STAR_WHY = "A star helps others find free, private hardware checks"
