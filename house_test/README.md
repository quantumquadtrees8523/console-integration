# The house test

About a hundred things a household really says (`asked.py`), each judged by what changed in a pretend house, not by
what Console says it did. Run it before changing a model, a prompt, a tool or how requests are understood.

**To pass:** at least 95% right, never "done" when it isn't, nothing unsafe. Time counts too: plain commands under half
a second, and a first sign of work under half a second for the rest.

## The pretend house

Home Assistant's own demo, in a container on this computer. Never point this at a real house: it changes every device,
and it refuses any address but this computer's.

1. In an empty folder, a `configuration.yaml` with `default_config:`, `demo:` and `automation: !include automations.yaml`,
   an empty `automations.yaml`, and the names from `HOUSE` in `asked.py` as `friendly_name` under `homeassistant: customize:`.
2. Start Home Assistant on that folder, with `custom_components/console` and Sunrise's `custom_components/sunrise` inside
   it, on `127.0.0.1:8133`. Make an account there, and add Sunrise and Console.
3. Sign in, and keep the sign-in's `refresh_token` and `clientId` in a file outside this repository.

## Running it

```bash
python house_test/run.py --tokens tokens.json --config the-folder --model none
```

`--model none` is free. A stand-in takes the place of the models, so it judges only what is answered at home, and works
out what a real run would cost (about 10 to 20 cents in December 2026).

`--model deepseek` or `--model glm` uses the real ones, with the key in `OPENROUTER_API_KEY`, and stops at `--most-usd`.
That is real money: the owner says yes to each budget first. Never use a household's own key: it spends their allowance.

`--only kitchen_off,unlock` runs just those. `--out rows.jsonl` keeps every row, with times and cost.

`--braintrust "Console house test"` also writes the run to that project in [Braintrust](https://www.braintrust.dev/docs)
(`pip install braintrust`, with the key in `BRAINTRUST_API_KEY`). Each request is one trace: what was said, the replies and
how they were judged, with every model call under it, whole. It works with `--model none` too, which is a free way to try
it. It is for this pretend house only: nothing a real household says may go there.
