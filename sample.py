"""Fictional help-desk articles for the local sample index."""

ARTICLES = {
    "accounts/recovery-codes.md": (
        "# Recovery codes\n\n"
        "Generate a recovery code before replacing your old device. Use each recovery code once. "
        "Print the list or store it in your password manager. Mark a code as used after signing in."
    ),
    "accounts/password-reset.md": (
        "# Password reset\n\n"
        "Open Account settings on the help portal. Choose Reset password. If the second factor is "
        "unavailable, sign in with a recovery code before changing the password."
    ),
    "accounts/recovery-checklist.md": (
        "# Account recovery checklist\n\n"
        "Contact support when you lose access to your phone and cannot sign in. The desk verifies "
        "your details and sends a short code for your support ticket."
    ),
    "devices/printer-setup.md": (
        "# Set up a printer\n\n"
        "Connect to the office network before adding the shared printer. Choose the floor from "
        "the device list and print one test page before submitting a larger job."
    ),
    "devices/printer-offline.md": (
        "# Printer offline\n\n"
        "Check that the printer is powered on and connected. Pause the print queue, remove duplicate "
        "jobs, then resume printing after the status changes to Ready."
    ),
    "access/network.md": (
        "# Remote network access\n\n"
        "Submit a request through the help portal before starting your first remote shift. "
        "Keep the ticket number. An approved request expires after ninety days."
    ),
    "access/visitor.md": (
        "# Visitor check-in\n\n"
        "Ask the host to reserve a visitor pass at least one day ahead. At the front desk, guests "
        "show identification and sign the visitor register."
    ),
    "operations/incident-handoff.md": (
        "# Incident handoff\n\n"
        "Summarize the current impact and next action in the service channel. Include the incident "
        "number, the time of the last check, and the engineer taking the next shift."
    ),
}

EXAMPLES = [
    {"label": "Exact recovery phrase", "query": '"recovery code"'},
    {"label": "Recovery terms", "query": "recovery code"},
    {"label": "Printer queue", "query": "printer queue"},
]
