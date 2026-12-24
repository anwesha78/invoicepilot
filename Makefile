PY ?= .venv/bin/python
export PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK = True

.PHONY: test eval eval-dev bench reset-demo run data fatura pause-eval resume-eval

test:            ## unit + rule tests (offline)
	$(PY) -m pytest -q -m "not live"

eval:            ## run the FROZEN test set end-to-end and compute every metric -> results/metrics.json, results/report.md
	$(PY) -m eval.run --split test --jobs 3 --skip-done
	$(PY) -m eval.metrics --split test

eval-dev:        ## same on the dev set (used for tuning)
	$(PY) -m eval.run --split dev --jobs 3
	$(PY) -m eval.metrics --split dev

bench:           ## reader benchmark on dev (OCR engines x vision models)
	$(PY) -m eval.bench

reset-demo:      ## clean demo DB snapshot -> deterministic demo results
	$(PY) -c "from app.resolve import reset_demo; print(reset_demo())"

run:             ## local server
	$(PY) -m uvicorn app.api:app --reload --port 8000

data:            ## regenerate synthetic data (refuses if the frozen test set exists)
	$(PY) data/generator/build.py

fatura:          ## download FATURA (CC BY 4.0) and build the stratified subset under data/external/ (git-ignored)
	$(PY) -m eval.fatura download
	$(PY) -m eval.fatura subset

pause-eval:      ## pause the background evaluation campaign at once (e.g. while recording a demo) so it uses no quota
	touch results/campaign.pause && kill -STOP $$(cat results/campaign.pid) && echo "campaign paused"

resume-eval:     ## resume it
	rm -f results/campaign.pause && kill -CONT $$(cat results/campaign.pid) && echo "campaign resumed"
