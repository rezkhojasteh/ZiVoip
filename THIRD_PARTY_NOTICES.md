# Third-party components

| Component | Location | License |
|---|---|---|
| [JsSIP](https://jssip.net/) | `panel/static/jssip.min.js` | MIT |
| [Vazirmatn font](https://github.com/rastikerdar/vazirmatn) | `panel/static/fonts/`, `smart_router/static/fonts/` | SIL Open Font License 1.1 |
| [Flask](https://flask.palletsprojects.com/), [gunicorn](https://gunicorn.org/), [requests](https://requests.readthedocs.io/) | installed by pip | BSD-3-Clause / MIT / Apache-2.0 |
| [Vosk](https://alphacephei.com/vosk/) and its models | downloaded by `install.sh` | Apache-2.0 |
| [Asterisk](https://www.asterisk.org/) | installed from Ubuntu packages | GPL-2.0 |

Asterisk is used as a separate program; ZiVoip only writes its configuration files.
