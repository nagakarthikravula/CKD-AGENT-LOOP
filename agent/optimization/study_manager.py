"""Supported Optuna 4.9.0 persistent SQLite study manager for Phase 7."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import optuna
from optuna.study import StudyDirection
from optuna.trial import FrozenTrial, Trial, TrialState

from agent.config import AgentConfig, ensure_execution_mode_supported
from agent.errors import CampaignConfigurationMismatchError, PersistenceError
from agent.optimization.trial_models import OptunaStudyRecord
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.search_space import (
    STARTUP_TRIAL_CONFIGS,
    canonical_to_optuna_params,
    compute_search_space_digest,
)
from shared.validators import validate_identifier


def _startup_key(model_type: str) -> str:
    return f"startup:v1:{model_type}"


def _params_match_expected(actual: dict, expected: dict) -> bool:
    if set(actual.keys()) != set(expected.keys()):
        return False
    for k, exp_v in expected.items():
        act_v = actual.get(k)
        if type(exp_v) is float or type(act_v) is float:
            if type(exp_v) is bool or type(act_v) is bool:
                return False
            try:
                if abs(float(act_v) - float(exp_v)) > 1e-12:
                    return False
            except Exception:
                return False
        elif act_v != exp_v or type(act_v) is not type(exp_v):
            return False
    return True


def make_study_name(campaign_id: str) -> str:
    return f"ckd_v2_{validate_identifier(campaign_id)}"


class OptunaStudyManager:
    """Manages one campaign-bound persistent Optuna TPESampler study via supported APIs."""

    def __init__(
        self,
        config: AgentConfig,
        study_db_path: Path | str,
        trial_registry: OptunaTrialRegistry,
    ) -> None:
        ensure_execution_mode_supported(config)
        self.config = config
        self.study_db_path = Path(study_db_path)
        self.trial_registry = trial_registry
        self._active_storages: list[optuna.storages.RDBStorage] = []
        self._cached_studies: dict[str, optuna.Study] = {}

    def close(self) -> None:
        """Dispose all cached SQLAlchemy/Optuna RDBStorage engines and clear study cache."""

        for st in self._active_storages:
            try:
                st.engine.dispose()
            except Exception:
                pass
        self._active_storages.clear()
        self._cached_studies.clear()

    @staticmethod
    def _advance_sampler_for_resume(
        sampler: optuna.samplers.TPESampler,
        existing_trial_count: int,
    ) -> None:
        """Deterministically advance fresh TPESampler RNG past prior trials on process restart."""

        if existing_trial_count <= 0:
            return
        for _ in range(existing_trial_count):
            try:
                sampler._rng.rng.randint(0, 1_000_000)
                sampler._random_sampler._rng.rng.randint(0, 1_000_000)
            except Exception:
                pass

    def _storage_url(self) -> str:
        resolved = self.study_db_path.resolve()
        return f"sqlite:///{resolved.as_posix()}"

    def _create_storage(self) -> optuna.storages.RDBStorage:
        try:
            self.study_db_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise PersistenceError(
                f"Failed to prepare Optuna study directory ({type(exc).__name__})"
            ) from exc
        return optuna.storages.RDBStorage(
            url=self._storage_url(),
            engine_kwargs={"connect_args": {"timeout": 30}},
        )

    def _build_sampler(self) -> optuna.samplers.TPESampler:
        opt_cfg = self.config.optimization
        return optuna.samplers.TPESampler(
            seed=opt_cfg.sampler_seed,
            n_startup_trials=opt_cfg.startup_trials,
        )

    def _verify_study_config(
        self,
        study: optuna.Study,
        *,
        campaign_id: str,
        expected_study_name: str,
        expected_digest: str,
    ) -> None:
        if study.study_name != expected_study_name:
            raise CampaignConfigurationMismatchError(
                f"Optuna study name mismatch: {study.study_name!r} != {expected_study_name!r}"
            )
        if study.direction != StudyDirection.MAXIMIZE:
            raise CampaignConfigurationMismatchError(
                f"Optuna study direction must be MAXIMIZE, got {study.direction.name}"
            )
        attrs = study.user_attrs
        if attrs.get("campaign_id") != campaign_id:
            raise CampaignConfigurationMismatchError(
                f"Optuna study campaign_id user_attr mismatch: {attrs.get('campaign_id')!r} != {campaign_id!r}"
            )
        if attrs.get("search_space_digest") != expected_digest:
            raise CampaignConfigurationMismatchError(
                "Optuna study search_space_digest does not match active V4 search policy"
            )
        if attrs.get("sampler_seed") != self.config.optimization.sampler_seed:
            raise CampaignConfigurationMismatchError(
                "Optuna study sampler_seed does not match AgentConfig"
            )
        if attrs.get("startup_trials") != self.config.optimization.startup_trials:
            raise CampaignConfigurationMismatchError(
                "Optuna study startup_trials does not match AgentConfig"
            )

    def _reconcile_startup_trials(
        self,
        study: optuna.Study,
        reg_rec: OptunaStudyRecord,
        *,
        campaign_id: str,
        models: tuple[str, ...],
    ) -> OptunaStudyRecord:
        """M2-P7-001: Verify & deterministically recover partial startup initialization."""

        expected_entries = [
            (_startup_key(m), m, canonical_to_optuna_params(m, hp))
            for m, hp in STARTUP_TRIAL_CONFIGS
            if m in models
        ]
        expected_by_key = {k: (m, p) for k, m, p in expected_entries}

        seen_keys: dict[str, list] = {}
        for t in study.get_trials(deepcopy=False):
            skey = t.user_attrs.get("startup_key")
            if skey is None and t.user_attrs.get("startup_coverage") is True and t.user_attrs.get("family"):
                skey = _startup_key(str(t.user_attrs["family"]))
            if skey is None:
                continue
            if skey not in expected_by_key:
                raise CampaignConfigurationMismatchError(
                    f"Unexpected startup trial key {skey!r} in Optuna study {study.study_name!r}"
                )
            exp_model, exp_params = expected_by_key[skey]
            actual_params = (
                dict(t.params)
                if t.params
                else dict(t.system_attrs.get("fixed_params", {}))
            )
            if t.user_attrs.get("family") != exp_model or not _params_match_expected(
                actual_params, exp_params
            ):
                raise CampaignConfigurationMismatchError(
                    f"Conflicting startup trial configuration detected for {skey!r}"
                )
            seen_keys.setdefault(skey, []).append(t)

        dups = [k for k, lst in seen_keys.items() if len(lst) > 1]
        if dups:
            raise PersistenceError(
                f"Duplicate startup trial keys detected in Optuna study: {dups}"
            )

        missing = [
            (skey, m, exp_params)
            for skey, m, exp_params in expected_entries
            if skey not in seen_keys
        ]
        if reg_rec.startup_enqueued and missing:
            raise PersistenceError(
                f"Inconsistent startup marker: startup_enqueued=True but missing Optuna startup trials {[k for k, _, _ in missing]}"
            )

        if not reg_rec.startup_enqueued:
            for skey, m, exp_params in missing:
                study.enqueue_trial(
                    exp_params,
                    user_attrs={
                        "startup_coverage": True,
                        "family": m,
                        "startup_key": skey,
                    },
                    skip_if_exists=True,
                )
            reg_rec = self.trial_registry.mark_startup_enqueued(campaign_id)
        return reg_rec

    def ensure_study_initialized(self, campaign_id: str) -> tuple[optuna.Study, OptunaStudyRecord]:
        """Initialize a new campaign study (enqueuing startup coverage once) or resume/recover safely."""

        ensure_execution_mode_supported(self.config)
        cid = validate_identifier(campaign_id)
        study_name = make_study_name(cid)
        models = tuple(self.config.optimization.supported_optimization_models)
        digest = compute_search_space_digest(supported_models=models)

        existing_reg = self.trial_registry.get_study_record(cid)
        existing_bindings = (
            self.trial_registry.list_trial_bindings(cid)
            if existing_reg is not None
            else []
        )
        storage_exists_on_disk = self.study_db_path.is_file() and self.study_db_path.stat().st_size > 0

        if existing_reg is not None and not storage_exists_on_disk:
            if existing_reg.startup_enqueued or existing_bindings:
                raise PersistenceError(
                    f"Optuna study storage missing at {self.study_db_path.name} for existing campaign {cid!r}; "
                    "refusing to silently create a replacement study"
                )

        storage = self._create_storage()
        self._active_storages.append(storage)
        sampler = self._build_sampler()

        try:
            all_names = set(optuna.get_all_study_names(storage=storage))
        except Exception as exc:
            self.close()
            raise PersistenceError(
                f"Failed to inspect Optuna study storage ({type(exc).__name__})"
            ) from exc

        if existing_reg is not None:
            if existing_reg.study_name != study_name:
                self.close()
                raise CampaignConfigurationMismatchError(
                    f"Campaign study mismatch: {existing_reg.study_name!r} != {study_name!r}"
                )
            if (
                existing_reg.sampler_seed != self.config.optimization.sampler_seed
                or existing_reg.startup_trials != self.config.optimization.startup_trials
                or existing_reg.search_space_digest != digest
            ):
                self.close()
                raise CampaignConfigurationMismatchError(
                    "Registered Optuna study metadata incompatible with current AgentConfig"
                )

            if existing_reg.study_name not in all_names:
                if existing_reg.startup_enqueued or existing_bindings:
                    self.close()
                    raise PersistenceError(
                        f"Registered Optuna study {existing_reg.study_name!r} missing from study storage; "
                        "refusing to silently replace"
                    )
                # Recover crash right after register_or_verify_study before optuna.create_study
                study = optuna.create_study(
                    study_name=study_name,
                    storage=storage,
                    sampler=sampler,
                    direction="maximize",
                    load_if_exists=False,
                )
                study.set_user_attr("campaign_id", cid)
                study.set_user_attr("objective", self.config.optimization.objective)
                study.set_user_attr("sampler", "TPESampler")
                study.set_user_attr("sampler_seed", self.config.optimization.sampler_seed)
                study.set_user_attr("startup_trials", self.config.optimization.startup_trials)
                study.set_user_attr("search_space_digest", digest)
                reg_rec = self._reconcile_startup_trials(
                    study, existing_reg, campaign_id=cid, models=models
                )
                self._cached_studies[cid] = study
                return study, reg_rec

            if cid in self._cached_studies:
                cached = self._cached_studies[cid]
                self._verify_study_config(
                    cached,
                    campaign_id=cid,
                    expected_study_name=study_name,
                    expected_digest=digest,
                )
                reg_rec = self._reconcile_startup_trials(
                    cached, existing_reg, campaign_id=cid, models=models
                )
                return cached, reg_rec

            study = optuna.load_study(
                study_name=study_name,
                storage=storage,
                sampler=sampler,
            )
            self._verify_study_config(
                study,
                campaign_id=cid,
                expected_study_name=study_name,
                expected_digest=digest,
            )
            reg_rec = self._reconcile_startup_trials(
                study, existing_reg, campaign_id=cid, models=models
            )
            prior_trials = len(study.get_trials(deepcopy=False))
            self._advance_sampler_for_resume(sampler, prior_trials)
            self._cached_studies[cid] = study
            return study, reg_rec

        # No optuna_studies row yet: refuse if study already exists unlinked in storage
        if study_name in all_names:
            self.close()
            raise CampaignConfigurationMismatchError(
                f"Unlinked Optuna study {study_name!r} already exists in study storage without campaign registry record"
            )

        reg_rec = self.trial_registry.register_or_verify_study(
            campaign_id=cid,
            study_name=study_name,
            sampler_seed=self.config.optimization.sampler_seed,
            startup_trials=self.config.optimization.startup_trials,
            search_space_digest=digest,
        )
        study = optuna.create_study(
            study_name=study_name,
            storage=storage,
            sampler=sampler,
            direction="maximize",
            load_if_exists=False,
        )
        study.set_user_attr("campaign_id", cid)
        study.set_user_attr("objective", self.config.optimization.objective)
        study.set_user_attr("sampler", "TPESampler")
        study.set_user_attr("sampler_seed", self.config.optimization.sampler_seed)
        study.set_user_attr("startup_trials", self.config.optimization.startup_trials)
        study.set_user_attr("search_space_digest", digest)

        reg_rec = self._reconcile_startup_trials(
            study, reg_rec, campaign_id=cid, models=models
        )
        self._cached_studies[cid] = study
        return study, reg_rec

    def load_existing_study(self, campaign_id: str) -> tuple[optuna.Study, OptunaStudyRecord]:
        """Strictly load an already-registered study without creating a new one."""

        cid = validate_identifier(campaign_id)
        reg_rec = self.trial_registry.get_study_record(cid)
        if reg_rec is None:
            raise PersistenceError(f"No Optuna study registered for campaign {cid!r}")
        if not self.study_db_path.is_file() or self.study_db_path.stat().st_size == 0:
            raise PersistenceError(
                f"Optuna study storage missing at {self.study_db_path.name} for {cid!r}"
            )
        models = tuple(self.config.optimization.supported_optimization_models)
        digest = compute_search_space_digest(supported_models=models)
        if cid in self._cached_studies:
            cached = self._cached_studies[cid]
            self._verify_study_config(
                cached,
                campaign_id=cid,
                expected_study_name=reg_rec.study_name,
                expected_digest=digest,
            )
            return cached, reg_rec

        storage = self._create_storage()
        self._active_storages.append(storage)
        sampler = self._build_sampler()
        all_names = set(optuna.get_all_study_names(storage=storage))
        if reg_rec.study_name not in all_names:
            self.close()
            raise PersistenceError(
                f"Registered Optuna study {reg_rec.study_name!r} missing from storage"
            )
        study = optuna.load_study(
            study_name=reg_rec.study_name,
            storage=storage,
            sampler=sampler,
        )
        self._verify_study_config(
            study,
            campaign_id=cid,
            expected_study_name=reg_rec.study_name,
            expected_digest=digest,
        )
        prior_trials = len(study.get_trials(deepcopy=False))
        self._advance_sampler_for_resume(sampler, prior_trials)
        self._cached_studies[cid] = study
        return study, reg_rec

    @staticmethod
    def ask_trial(study: optuna.Study) -> Trial:
        return study.ask()

    @staticmethod
    def get_trial(study: optuna.Study, trial_number: int) -> FrozenTrial | None:
        for t in study.get_trials(deepcopy=False):
            if t.number == trial_number:
                return t
        return None

    @staticmethod
    def tell_trial(
        study: optuna.Study,
        trial_number: int,
        *,
        state: Literal["COMPLETE", "FAIL"],
        value: float | None = None,
    ) -> FrozenTrial:
        if state == "COMPLETE":
            if value is None:
                raise ValueError("COMPLETE Optuna trial requires a finite objective value")
            return study.tell(trial_number, float(value), state=TrialState.COMPLETE)
        return study.tell(trial_number, state=TrialState.FAIL)
