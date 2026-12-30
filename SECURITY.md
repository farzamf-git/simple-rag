# Security

To report a vulnerability, use GitHub's **Security > Report a vulnerability** on this repository.
Do not open a public issue for it, and leave out credentials and personal data.
Include the affected commit, what you expected, what happened and the smallest way to reproduce it.

The deployed Runtime accepts calls only through the Gateway it names (JWT mode) or with IAM (standalone).
Do not change `AuthMode` or the allowed client to open it to other callers.
