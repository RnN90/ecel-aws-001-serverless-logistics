# Prefixo portável, previamente instalado e verificado.
TOOLCHAIN ?= $(CURDIR)/local/quality
BIN := $(TOOLCHAIN)/bin

.PHONY: test package quality-python verify-toolchain repository-check terraform-offline
verify-toolchain:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=scripts python3 -c 'from portable_quality import PortableToolchain; PortableToolchain("$(TOOLCHAIN)", "local/cache").verify()'

repository-check:
	python3 -B scripts/repository_checks.py --root .

test:
	PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 "$(BIN)/pytest" -q

quality-python:
	"$(BIN)/ruff" format --check src tests scripts/package.py scripts/terraform_offline.py scripts/quality_lab.py scripts/pipeline.py scripts/frontend.py scripts/remote_scanner_guard.py
	"$(BIN)/ruff" check src tests scripts/package.py scripts/terraform_offline.py scripts/quality_lab.py scripts/pipeline.py scripts/frontend.py scripts/remote_scanner_guard.py
	"$(BIN)/mypy" src scripts/package.py scripts/terraform_offline.py scripts/pipeline.py scripts/frontend.py scripts/remote_scanner_guard.py
	$(MAKE) test
	UV_OFFLINE=1 UV_CACHE_DIR="$(CURDIR)/local/cache/uv" "$(BIN)/uv" lock --check --offline --no-python-downloads --python "$(TOOLCHAIN)/runtime/cpython-3.13.18-linux-x86_64-gnu/bin/python3.13"

package:
	python3 -B scripts/package.py

# Aquisição (única etapa com rede): módulos Git fixados por SHA em terraform/environments/lab/.terraform/modules.
# Os demais alvos só conferem e usam o que foi adquirido.
.PHONY: terraform-modules
terraform-modules:
	env -u TF_DATA_DIR CHECKPOINT_DISABLE=1 "$(BIN)/terraform" -chdir=terraform/environments/lab get -no-color

terraform-offline: package
	python3 -B scripts/terraform_offline.py "$(BIN)/terraform" "$(PROVIDER_MIRROR)"

.PHONY: quality quality-iac
quality: verify-toolchain repository-check quality-python terraform-offline quality-iac

quality-iac:
	python3 -B scripts/quality_lab.py --toolchain "$(TOOLCHAIN)" $(if $(RS001_RECORD),--acceptance "$(RS001_RECORD)") --evidence "$(QUALITY_EVIDENCE)"

# Frontend: lockfile congelado, advisories, tipos, testes e build. Roda sem credenciais cloud.
BUN ?= bun
.PHONY: web
web:
	cd web && "$(BUN)" install --frozen-lockfile --ignore-scripts && "$(BUN)" audit && "$(BUN)" run check && "$(BUN)" test && "$(BUN)" run build
