from material_convert.core.config.loader import ConfigLoader
from material_convert.core.config.validator import ConfigValidator
from material_convert.core.logger import LogLevel, Logger


def make_fake_cmds(plugin_loaded=False, plugin_error=None,
                   attr_exists=True, node_create_error=None):
    class FakeCmds:
        def __init__(self):
            self.calls = []
            self.plugin_loaded = plugin_loaded
            self.plugin_error = plugin_error
            self.attr_exists = attr_exists
            self.node_create_error = node_create_error
            self.missing_attrs = set()
            self.attr_types = {
                "inColor": "float3", "colOffset": "float3",
                "multiply": "float3", "add": "float3",
                "xsiMode": "bool", "updatedMode": "bool",
                "lightness_mode": "enum", "adv_exposure_mode": "enum",
                "nitsPerUnit": "float", "enableUnits": "bool",
            }
            self.attr_enums = {
                "lightness_mode": ["Standard:Advanced"],
                "adv_exposure_mode": ["Gain:F-Stops:Printer Lights"],
            }
            self.attr_ranges = {}

        def pluginInfo(self, plugin, query=True, loaded=True):
            self.calls.append(("pluginInfo", plugin))
            return self.plugin_loaded

        def loadPlugin(self, plugin):
            self.calls.append(("loadPlugin", plugin))
            if self.plugin_error is not None:
                raise self.plugin_error
            self.plugin_loaded = True

        def shadingNode(self, node_type, **kwargs):
            self.calls.append(("shadingNode", node_type))
            if self.node_create_error is not None:
                raise self.node_create_error
            return f"tmp_{node_type}"

        def attributeQuery(self, attr, node=None, **kwargs):
            self.calls.append(("attributeQuery", attr, node))
            if kwargs.get("exists"):
                return self.attr_exists and attr not in self.missing_attrs
            if kwargs.get("attributeType"):
                if node == "tmp_PxrColorCorrect" and attr in {
                        "rgbGain", "gamma", "contrast", "contrastPivot",
                        "outputMin", "outputMax", "hsv"}:
                    return "float3"
                return self.attr_types.get(attr, "float")
            if kwargs.get("listEnum"):
                return self.attr_enums.get(attr)
            if kwargs.get("min") or kwargs.get("max"):
                bounds = self.attr_ranges.get(attr)
                if not bounds:
                    raise RuntimeError("no hard bound")
                value = bounds[0] if kwargs.get("min") else bounds[1]
                if value is None:
                    raise RuntimeError("no hard bound")
                return [value]
            return self.attr_exists

        def objExists(self, node):
            self.calls.append(("objExists", node))
            return True

        def delete(self, node):
            self.calls.append(("delete", node))

    return FakeCmds()


def test_plugin_failure_skips_without_errors():
    """A missing renderer plugin must skip the whole group, never ERROR/WARN."""
    fake = make_fake_cmds(plugin_error=RuntimeError("plugin not installed"))
    validator = ConfigValidator(cmds_module=fake, logger=Logger())
    results, summary = validator.validate_all()
    assert summary["error"] == 0
    assert summary["warn"] == 0
    # each of the three plugins (mtoa / redshift4maya / vrayformaya) emits at least one SKIP
    assert summary["skip"] >= 3
    assert all(r.level != LogLevel.ERROR and r.level != LogLevel.WARN for r in results)


def test_plugin_still_unloaded_after_load_is_skipped():
    fake = make_fake_cmds()
    fake.loadPlugin = lambda plugin: None
    validator = ConfigValidator(cmds_module=fake, logger=Logger())
    assert validator._check_plugin("mtoa", "scope") == "skip"


def test_plugin_loaded_emits_info():
    fake = make_fake_cmds(plugin_loaded=True)
    validator = ConfigValidator(cmds_module=fake, logger=Logger())
    validator._check_plugin("mtoa", "scope")
    levels = [r.level for r in validator._results]
    assert LogLevel.INFO in levels
    assert any("loaded" in r.detail for r in validator._results)


def test_create_temp_failure_emits_error():
    fake = make_fake_cmds(node_create_error=RuntimeError("unknown node type"))
    validator = ConfigValidator(cmds_module=fake, logger=Logger())
    node = validator._create_temp("Nope", "shader", "scope")
    assert node is None
    errors = [r for r in validator._results if r.level == LogLevel.ERROR]
    assert len(errors) == 1
    assert "could not be created" in errors[0].detail


def test_check_attr_ok_and_not_found():
    fake = make_fake_cmds(attr_exists=True)
    validator = ConfigValidator(cmds_module=fake, logger=Logger())
    validator._check_attr("n1", "T1", "attrA", "s", "descA")
    fake.attr_exists = False
    validator._check_attr("n1", "T1", "attrB", "s", "descB")
    levels = [r.level for r in validator._results]
    assert levels == [LogLevel.OK, LogLevel.ERROR]
    assert "NOT FOUND" in validator._results[1].detail


def test_validate_all_summary_and_cleanup():
    fake = make_fake_cmds(plugin_loaded=True)
    validator = ConfigValidator(cmds_module=fake, logger=Logger())
    results, summary = validator.validate_all()
    assert summary["ok"] > 0
    assert summary["error"] == 0
    assert summary["total"] == len(results)
    assert summary["total"] == sum(
        summary[k] for k in ("ok", "error", "warn", "skip", "info")
    )
    assert any(c[0] == "delete" for c in fake.calls)
    assert validator._created == []


def test_displacement_sentinel_creates_node():
    fake = make_fake_cmds(plugin_loaded=True)
    validator = ConfigValidator(cmds_module=fake, logger=Logger())
    config = ConfigLoader().get_material_config("aiStandardSurface")
    assert config.displacement_node_type == "displacementShader"
    validator._validate_displacement(config, "material/aiStandardSurface")
    infos = [r for r in validator._results if r.level == LogLevel.INFO]
    assert any("sentinel" in r.detail for r in infos)
    assert any("node_type 'displacementShader' created" in r.detail for r in validator._results)
    assert all(r.level != LogLevel.ERROR for r in validator._results)


def test_cc_validator_reports_missing_attr_type_and_range_field_paths():
    from material_convert.core.config.loader import CCParamMapping

    fake = make_fake_cmds(plugin_loaded=True)
    validator = ConfigValidator(cmds_module=fake, logger=Logger())
    loader = ConfigLoader()

    mapping = loader.get_cc_target_config("arnold").get_mode("default").params[0]
    fake.missing_attrs.add("multiply")
    validator._validate_cc_mapping("tmp", "aiColorCorrect", mapping,
                                   "colorCorrection/aiColorCorrect",
                                   "modes[0].params[0]")
    errors = [r for r in validator._results if r.level == LogLevel.ERROR]
    assert any("modes[0].params[0]" in r.detail and "NOT FOUND" in r.detail
               for r in errors)

    fake.missing_attrs.clear()
    fake.attr_types["multiply"] = "float"
    validator._results = []
    validator._validate_cc_mapping("tmp", "aiColorCorrect", mapping,
                                   "colorCorrection/aiColorCorrect",
                                   "modes[0].params[0]")
    errors = [r for r in validator._results if r.level == LogLevel.ERROR]
    assert any("modes[0].params[0].type" in r.detail
               and "expected 'rgb'" in r.detail for r in errors)

    fake.attr_types["gamma"] = "float"
    fake.attr_ranges["gamma"] = (0.0, 1.0)
    bad_range = CCParamMapping(
        parameter="gamma", attribute="gamma", type="float",
        encoding="identity_float", range=(0.0, 10.0))
    validator._results = []
    validator._validate_cc_mapping("tmp", "aiColorCorrect", bad_range,
                                   "colorCorrection/aiColorCorrect",
                                   "modes[0].params[3]")
    errors = [r for r in validator._results if r.level == LogLevel.ERROR]
    assert any("modes[0].params[3].range" in r.detail
               and "hard maximum" in r.detail for r in errors)


def test_cc_validator_reports_invalid_bool_and_enum_switches():
    from material_convert.core.config.loader import CCCondition

    fake = make_fake_cmds(plugin_loaded=True)
    validator = ConfigValidator(cmds_module=fake, logger=Logger())
    validator._validate_cc_condition(
        "tmp", "RedshiftColorCorrection", CCCondition("xsiMode", 2),
        "colorCorrection/RedshiftColorCorrection", "modes[0].when[0]")
    validator._validate_cc_condition(
        "tmp", "VRayColorCorrection", CCCondition("adv_exposure_mode", 9),
        "colorCorrection/VRayColorCorrection", "modes[2].when[1]")
    errors = [r for r in validator._results if r.level == LogLevel.ERROR]
    assert any("modes[0].when[0].value" in r.detail and "boolean" in r.detail
               for r in errors)
    assert any("modes[2].when[1].value" in r.detail and "enum" in r.detail
               for r in errors)


def test_cc_validator_skips_missing_plugin_without_errors():
    fake = make_fake_cmds(plugin_error=RuntimeError("missing plugin"))
    validator = ConfigValidator(cmds_module=fake, logger=Logger())
    validator.validate_color_correction()
    assert all(r.level != LogLevel.ERROR for r in validator._results)
    assert any(r.level == LogLevel.SKIP for r in validator._results)


def test_emission_scale_validator_checks_maya_attribute_types():
    fake = make_fake_cmds(plugin_loaded=True)
    validator = ConfigValidator(cmds_module=fake, logger=Logger())
    loader = ConfigLoader()
    ai = loader.get_material_config("aiOpenPBRSurface")
    rs = loader.get_material_config("RedshiftOpenPBRMaterial")
    standard = loader.get_material_config("aiStandardSurface")

    validator._results = []
    validator._validate_emission_scale(ai, "material/aiOpenPBRSurface")
    validator._validate_emission_scale(rs, "material/RedshiftOpenPBRMaterial")
    assert [r.level for r in validator._results] == [LogLevel.OK, LogLevel.OK]
    validator._results = []
    validator._validate_emission_scale(standard, "material/aiStandardSurface")
    assert validator._results == []

    fake.attr_types["nitsPerUnit"] = "string"
    fake.attr_types["enableUnits"] = "float"
    validator._results = []
    validator._validate_emission_scale(ai, "material/aiOpenPBRSurface")
    validator._validate_emission_scale(rs, "material/RedshiftOpenPBRMaterial")
    errors = [r for r in validator._results if r.level == LogLevel.ERROR]
    assert any("numeric attribute" in r.detail for r in errors)
    assert any("boolean attribute" in r.detail for r in errors)

    fake.attr_types["nitsPerUnit"] = "float"
    fake.missing_attrs.add("nitsPerUnit")
    validator._results = []
    validator._validate_emission_scale(ai, "material/aiOpenPBRSurface")
    errors = [r for r in validator._results if r.level == LogLevel.ERROR]
    assert any("NOT FOUND" in r.detail and "aiOptions" in r.detail
               for r in errors)


def test_emission_scale_validator_reports_query_failure():
    fake = make_fake_cmds(plugin_loaded=True)
    original = fake.attributeQuery

    def broken(attr, node=None, **kwargs):
        if kwargs.get("type") == "aiOptions":
            raise RuntimeError("query failed")
        return original(attr, node=node, **kwargs)

    fake.attributeQuery = broken
    validator = ConfigValidator(cmds_module=fake, logger=Logger())
    config = ConfigLoader().get_material_config("aiOpenPBRSurface")
    validator._validate_emission_scale(config, "material/aiOpenPBRSurface")
    errors = [r for r in validator._results if r.level == LogLevel.ERROR]
    assert any("attributeQuery failed" in r.detail for r in errors)
