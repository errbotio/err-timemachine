err-timemachine
===============

*This is a plugin for [errbot](https://errbot.io/)
that records and indexes your chatroom history so you can search past messages.*


Installation
------------

### Using Errbot's `!repos install`

Execute `!repos install errbotio/err-timemachine`.

Dependencies can be installed using `pip install -r requirements.txt` on the command line
or automatically by the bot by setting `AUTOINSTALL_DEPS = True` in your `config.py`.

### Using `pip` (entry point package)

```bash
pip install git+https://github.com/errbotio/err-timemachine.git
```

Errbot will automatically discover the plugin via the `errbot.plugins` entry point.


Usage
-----

Execute `!help TimeMachine` to get an overview of available commands.

### Examples

```text
!justnow
!lasthour
!lastday
!q blah
!q ts:20260826
!q ts:[20260826 TO 20260827]
!q blah AND ts:[20260826 TO 20260827]
!q from_node:alice
```

Queryable fields: `ts` (`DATETIME`), `body` (`TEXT`), `from_node`, `from_domain`, `from_resource`, `to_node`, `to_domain`, and `to_resource` (`ID`).


Testing & Development
---------------------

Requires Python 3.12 or newer.

1. Create a virtual environment and install the plugin with development dependencies:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install ".[dev]"
   ```

2. Run the test suite:

   ```bash
   pytest -v
   ```

3. Run linting, import sorting, and formatting checks (or install the git pre-commit hook):

   ```bash
   ruff check .
   ruff format --check .
   ```

   To run checks automatically before every commit:

   ```bash
   pre-commit install
   pre-commit run --all-files
   ```
