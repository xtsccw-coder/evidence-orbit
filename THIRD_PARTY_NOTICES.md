# Third-party notices

This project uses only Python standard-library modules at runtime. It does not vendor third-party Python packages.

The project can fetch and link to external services and sources, including RSS publishers, PubMed, arXiv, Hugging Face, GitHub and user-selected model APIs. Each service keeps its own terms, trademarks, data rights and rate limits.

The repository does not grant permission to copy or redistribute the full text, images, paywalled material or trademarks of those sources. Keep attribution and source URLs in generated reports.

The web UI includes local styling and JavaScript written for this project. No external CDN is required for the static portal.

## Windows desktop distribution

The desktop executable embeds CPython, Tcl/Tk, OpenSSL and the PyInstaller bootloader. The About window includes their notices. OpenSSL is distributed under Apache License 2.0, copyright The OpenSSL Project Authors. PyInstaller's bootloader exception applies to the packaged application. No Python package installation is required by the user.

Desktop queries go to Bing News, Google News and selected [specialist indexes and publishers](docs/CHANNELS_ZH.md). Magpie and other model services are optional, separately provided integrations. No model, account or third-party gateway is bundled. Publication names, headlines and linked articles belong to their respective owners.
