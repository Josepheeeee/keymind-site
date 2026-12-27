"""通用台账 DDL 与可按品类注册的字段声明。"""

import json
import sqlite3
from dataclasses import dataclass, field


DDL = """
PRAGMA foreign_keys = ON;
CREATE TABLE product_models (
    model_id TEXT PRIMARY KEY NOT NULL,
    category TEXT NOT NULL,
    brand TEXT NOT NULL,
    model_name TEXT NOT NULL,
    aliases_json TEXT NOT NULL,
    data_tier TEXT NOT NULL CHECK (data_tier IN ('experimental_v3', 'verified_v09')),
    source_video_count INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (model_id, category)
);
CREATE TABLE product_versions (
    version_id TEXT PRIMARY KEY NOT NULL,
    model_id TEXT NOT NULL,
    category TEXT NOT NULL,
    variant_label TEXT NOT NULL,
    switch_name_norm TEXT,
    price_min_fen INTEGER,
    price_max_fen INTEGER,
    price_basis TEXT NOT NULL CHECK (price_basis IN ('video_estimate', 'official_verified', 'unknown')),
    unknown_core_fields_json TEXT NOT NULL,
    audio_clips_json TEXT NOT NULL,
    raw_variant_keys_json TEXT NOT NULL,
    FOREIGN KEY (model_id, category) REFERENCES product_models(model_id, category),
    CHECK (price_max_fen IS NULL OR price_max_fen >= price_min_fen)
);
CREATE TABLE attribute_schema (
    category TEXT NOT NULL,
    canonical_key TEXT NOT NULL,
    label_zh TEXT NOT NULL,
    value_type TEXT NOT NULL CHECK (value_type IN ('number', 'range', 'enum', 'bool', 'text')),
    canonical_unit TEXT,
    is_core_pin INTEGER NOT NULL CHECK (is_core_pin IN (0,1)),
    enum_values_json TEXT,
    aliases_json TEXT NOT NULL,
    asr_fix_rules_json TEXT,
    PRIMARY KEY (category, canonical_key)
);
CREATE TABLE version_attributes (
    attr_id INTEGER PRIMARY KEY,
    version_id TEXT NOT NULL REFERENCES product_versions(version_id),
    attr_tier TEXT NOT NULL CHECK (attr_tier IN ('core_normalized','long_tail_raw')),
    canonical_key TEXT,
    raw_key TEXT NOT NULL,
    value_raw TEXT NOT NULL,
    value_norm_num REAL,
    value_norm_num_max REAL,
    value_norm_str TEXT,
    unit TEXT,
    inherited_from_model INTEGER NOT NULL CHECK (inherited_from_model IN (0,1)),
    asr_corrected INTEGER NOT NULL CHECK (asr_corrected IN (0,1)),
    source_bvid TEXT,
    source_ts TEXT,
    source_quote TEXT,
    CHECK ((attr_tier = 'core_normalized') = (canonical_key IS NOT NULL))
);
CREATE TABLE version_narratives (
    narrative_id INTEGER PRIMARY KEY,
    version_id TEXT NOT NULL REFERENCES product_versions(version_id),
    facet TEXT NOT NULL CHECK (facet IN (
        'sound_impression','feel_impression','pros','cons','usage_scene','build_detail')),
    text TEXT NOT NULL,
    quote TEXT,
    inherited_from_model INTEGER NOT NULL CHECK (inherited_from_model IN (0,1)),
    source_bvid TEXT,
    source_ts TEXT
);
CREATE TABLE version_search_docs (
    version_id TEXT PRIMARY KEY NOT NULL REFERENCES product_versions(version_id),
    doc_structured_text TEXT NOT NULL,
    doc_longtail_text TEXT NOT NULL,
    doc_full_text TEXT NOT NULL,
    doc_sha256 TEXT NOT NULL
);
CREATE INDEX models_category ON product_models(category);
CREATE INDEX versions_model ON product_versions(model_id);
CREATE INDEX versions_category_price ON product_versions(category,price_min_fen);
CREATE INDEX attrs_version ON version_attributes(version_id,canonical_key);
CREATE INDEX attrs_key_num ON version_attributes(canonical_key,value_norm_num);
CREATE INDEX attrs_tier ON version_attributes(attr_tier,version_id);
CREATE INDEX narratives_version ON version_narratives(version_id,facet);
"""


@dataclass(frozen=True)
class Field:
    label_zh: str
    value_type: str
    canonical_unit: str | None = None
    is_core_pin: bool = False
    enum_values: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    asr_fix_rules: dict[str, str] = field(default_factory=dict)


KEYBOARD_SCHEMA = {
    "price_fen": Field("价格", "range", "fen", True, aliases=(
        "售价", "全套价格", "首发价", "首发价格", "首发售价", "起售价", "预售起售价", "参考价",
        "价格区间", "售价区间", "价格线索", "版本价格", "版本售价", "到手价", "定价", "现价",
        "整机价格", "成品价格", "成品价格区间", "日常价格", "日常售价", "活动价格", "零售价",
        "购买价格", "预售价格", "官方售价", "京东售价", "最低售价", "首发活动价", "首发到手价",
        "价格档", "price_clue")),
    "layout_pct": Field("配列", "number", "%", True, aliases=("键盘配列", "布局", "键位布局"),
                        asr_fix_rules={"七五": "75%", "九八": "98%", "八七": "87%",
                                       "六八": "68%", "全尺寸": "100%"}),
    "has_numpad": Field("数字小键盘", "bool", is_core_pin=True,
                        aliases=("小键盘", "数字区", "数字键区", "数字键盘", "是否有小键盘")),
    "has_knob": Field("旋钮", "bool", is_core_pin=True, aliases=("音量旋钮", "是否有旋钮")),
    "has_screen": Field("屏幕", "bool", is_core_pin=True, aliases=("显示屏", "小屏幕")),
    "color_family": Field("配色", "text", is_core_pin=True, aliases=("颜色", "外壳颜色", "color_name"),
                          asr_fix_rules={"杨极": "阳极"}),
    "connectivity": Field("连接方式", "enum", is_core_pin=True,
                          enum_values=("wired_only", "dual_mode", "tri_mode", "wireless"),
                          aliases=("连接", "连接模式", "三模", "连接类型")),
    "battery_mah": Field("电池容量", "number", "mAh", True, aliases=("电池", "电量", "电池配置")),
    "polling_rate_hz": Field("回报率", "number", "Hz", aliases=("轮询率", "USB回报率")),
    "low_latency_mode": Field("低延迟模式", "bool", aliases=("低延时模式",)),
    "front_height_mm": Field("前高", "number", "mm", True, aliases=("前端高度", "有效前高", "键盘前高")),
    "weight_g": Field("重量", "number", "g", True, aliases=("整机重量", "成品重量", "键盘重量", "净重"),
                      asr_fix_rules={"两千克": "2000g"}),
    "typing_angle_deg": Field("打字角度", "number", "°", aliases=("输入角度", "倾斜角度", "打字倾角")),
    "case_material": Field("外壳材质", "enum", is_core_pin=True,
                           enum_values=("aluminum", "plastic", "pc", "acrylic", "wood"),
                           aliases=("外壳", "外壳材料", "机身材质", "壳体材质")),
    "mount_structure": Field("结构", "enum", enum_values=("gasket", "top", "tray", "leaf_spring"),
                             aliases=("内胆结构", "固定结构", "安装结构", "键盘结构"),
                             asr_fix_rules={"干湿特": "Gasket", "gas": "Gasket"}),
    "plate_material": Field("定位板材质", "enum", enum_values=("pc", "fr4", "pom", "pp", "aluminum", "brass"),
                            aliases=("定位板", "定位板材料")),
    "hotswap": Field("热插拔", "bool", is_core_pin=True,
                     aliases=("轴体热插拔", "全键热插拔", "支持热插拔", "轴体安装方式", "轴座")),
    "keycap_material": Field("键帽材质", "enum", enum_values=("pbt", "abs", "pc"),
                             aliases=("键帽", "键帽材料", "键帽材质与工艺", "键帽工艺"),
                             asr_fix_rules={"PPT": "PBT"}),
    "keycap_profile": Field("键帽高度", "enum", enum_values=("cherry", "oem", "mda", "xda", "sa", "moa"),
                            aliases=("键帽规格", "键帽轮廓")),
    "switch_type": Field("轴体类型", "enum", is_core_pin=True,
                         enum_values=("linear", "tactile", "clicky", "magnetic", "low_profile"),
                         aliases=("轴体种类", "轴类型")),
    "switch_name": Field("轴体名称", "text", is_core_pin=True,
                         aliases=("轴体", "轴名", "轴体型号", "switch_name_norm")),
    "quiet_flag": Field("静音", "bool", is_core_pin=True, aliases=("静音轴", "是否静音", "静音设计")),
    "actuation_force_gf": Field("触发压力", "number", "gf", True,
                                aliases=("触发力度", "压力克数", "触发克数", "压力", "导通压力")),
    "total_travel_mm": Field("总行程", "number", "mm", aliases=("行程", "总键程", "触底行程")),
}


def encode(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def create_schema(db: sqlite3.Connection):
    db.executescript(DDL)


def register_schema(db: sqlite3.Connection, category: str, fields: dict[str, Field]):
    db.executemany(
        "INSERT INTO attribute_schema VALUES (?,?,?,?,?,?,?,?,?)",
        [(category, key, f.label_zh, f.value_type, f.canonical_unit, int(f.is_core_pin),
          encode(f.enum_values) if f.enum_values else None, encode(f.aliases),
          encode(f.asr_fix_rules) if f.asr_fix_rules else None)
         for key, f in fields.items()],
    )


def load_schema(db: sqlite3.Connection, category: str) -> dict[str, Field]:
    rows = db.execute("""SELECT canonical_key,label_zh,value_type,canonical_unit,is_core_pin,
                         enum_values_json,aliases_json,asr_fix_rules_json
                         FROM attribute_schema WHERE category=? ORDER BY canonical_key""", (category,))
    return {key: Field(label, kind, unit, bool(pin), tuple(json.loads(enums or "[]")),
                       tuple(json.loads(aliases)), json.loads(rules or "{}"))
            for key, label, kind, unit, pin, enums, aliases, rules in rows}
