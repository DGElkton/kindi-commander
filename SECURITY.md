# Reporting a security issue

Use the repository's Security tab to report a vulnerability privately if available. Otherwise ask for a private contact channel in an issue without disclosing the vulnerability. Keep exploit details and credentials out of public issues.

Include the affected build, impact and minimal reproduction with fictional data. Never upload raw Docker inspection output, login tokens, unredacted logs, API keys, model folders or backups. A backup may contain credentials in container.json and data.tar. Rotate exposed keys.

Commander runs under the current desktop account and can control local Docker. Use a trusted Docker installation. Review downloaded installer scripts and selected image sources. Restrict LAN access to trusted clients. A directory marker helps prevent accidental removal and cannot establish trust against a malicious local user or container.
