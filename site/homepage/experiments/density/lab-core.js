/* 密度实验 · 物性观察所 — 纯逻辑内核（无 DOM 依赖，可 Node 直接测试）
 * 单位约定：质量 m [kg]，体积 V [L]，密度 ρ = m/V [kg/L]（= g/cm³ = 10³ kg/m³）
 * 物理近似：理想不可压缩液体、液面高度固定、物体无旋转、竖直一维运动、线性粘滞阻尼。
 */
(function (root, factory) {
  var api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.LabCore = api;
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  // ---------------------------------------------------------------- 数据表
  var MATERIALS = [
    { key: 'foam',   name: '泡沫',   rho: 0.05,  color: '#e6e0d0', note: '多孔塑料，极轻' },
    { key: 'wood',   name: '木材',   rho: 0.60,  color: '#a9713f', note: '松木近似值' },
    { key: 'ice',    name: '冰',     rho: 0.917, color: '#bfe4ee', note: '0 °C 纯冰' },
    { key: 'brick',  name: '砖',     rho: 1.80,  color: '#a5503c', note: '常见黏土砖' },
    { key: 'aluminum', name: '铝',   rho: 2.70,  color: '#c9d0d4', note: '纯铝' },
    { key: 'iron',   name: '铁',     rho: 7.87,  color: '#6f7a80', note: '纯铁' },
    { key: 'gold',   name: '金',     rho: 19.3,  color: '#e3b652', note: '纯金' },
    { key: 'custom', name: '自定义', rho: null,  color: '#b98a5e', note: '手动设定 m 与 V' }
  ];

  var LIQUIDS = [
    { key: 'water',   name: '水',    rho: 1.00, desc: 'ρ = 1.000 kg/L' },
    { key: 'oil',     name: '油',    rho: 0.92, desc: 'ρ = 0.920 kg/L' },
    { key: 'mercury', name: '水银',  rho: 13.6, desc: 'ρ = 13.600 kg/L' },
    { key: 'custom',  name: '自定义', rho: null, desc: '自行输入密度' },
    { key: 'vacuum',  name: '真空',  rho: 0,    desc: 'ρ = 0 · 无浮力' }
  ];

  var MODES = [
    { key: 'free',  name: '自由探索',    short: '自由',   desc: '质量与体积均可独立调节。改变任一参数都会改写密度 ρ = m / V。' },
    { key: 'sameV', name: '同体积 · 5 L', short: '同体积', desc: '固定 V = 5 L；更换材质时联动 m = ρ × 5。控制变量：体积。' },
    { key: 'sameM', name: '同质量 · 5 kg', short: '同质量', desc: '固定 m = 5 kg；更换材质时联动 V = 5 / ρ。控制变量：质量。' }
  ];

  var LIMITS = {
    mass:   { min: 0.01, max: 1000 },
    volume: { min: 0.05, max: 200 },
    liquid: { min: 0.01, max: 25 }
  };

  var CONST = {
    G_PX: 1500,          // 屏幕像素重力加速度（教学近似，与物体尺寸无关）
    DAMP_WATER: 2.4,     // 液体内线性阻尼系数 [1/s]
    DAMP_VACUUM: 0.12,   // 真空内近似无阻尼
    EQUAL_TOL: 0.03,     // 密度相等判定容差（3%）
    SETTLE_V: 7,         // 静止速度阈值 [px/s]
    SETTLE_A: 26,        // 静止加速度阈值 [px/s²]
    SAME_V: 5,
    SAME_M: 5
  };

  // ---------------------------------------------------------------- 工具
  function clamp(v, a, b) { return v < a ? a : (v > b ? b : v); }
  function isFiniteNumber(v) { return typeof v === 'number' && isFinite(v); }

  /** 对数滑杆：t ∈ [0,1000] → [min,max] */
  function sliderToValue(t, min, max) {
    return min * Math.pow(max / min, clamp(t, 0, 1000) / 1000);
  }
  /** 数值 → 对数滑杆位置 */
  function valueToSlider(v, min, max) {
    var x = clamp(v, min, max);
    return clamp(Math.log(x / min) / Math.log(max / min), 0, 1) * 1000;
  }

  /**
   * 输入校验。返回 {ok, value, clamped, message}
   * ok=false 表示输入非法（空 / 非数字 / 非正），调用方应保留原值。
   */
  function validateNumber(raw, min, max, label) {
    if (raw === '' || raw === null || raw === undefined) {
      return { ok: false, value: null, clamped: false, message: label + '不能为空' };
    }
    var v = typeof raw === 'number' ? raw : Number(String(raw).trim());
    if (!isFiniteNumber(v) || v <= 0) {
      return { ok: false, value: null, clamped: false, message: label + '需为大于 0 的数字' };
    }
    if (v < min || v > max) {
      return {
        ok: true, value: clamp(v, min, max), clamped: true,
        message: label + '已限制在 ' + min + ' ~ ' + max + ' 范围'
      };
    }
    return { ok: true, value: v, clamped: false, message: '' };
  }

  function density(m, V) { return V > 0 ? m / V : 0; }

  /** 由体积得到立方体可视边长（像素），立方根映射 + 可视限幅 */
  function cubeSize(V, tankW, liquidDepth) {
    var k = tankW / 12.5;
    var a = k * Math.cbrt(Math.max(V, 0.001));
    return clamp(a, 24, Math.min(tankW * 0.46, liquidDepth * 0.80));
  }

  /** 相对液面的深度 d（向下为正）→ 实时浸没比例 f ∈ [0,1] */
  function submersionFraction(d, a) {
    return clamp((d + a / 2) / a, 0, 1);
  }

  /**
   * 平衡态预测（≠ 当前运动状态）
   * 返回 {rhoObj, rhoLiquid, ratio, fEq, relation, verdict, verdictText}
   */
  function predict(m, V, rhoLiquid, isVacuum) {
    var rhoObj = density(m, V);
    if (isVacuum || rhoLiquid <= 0) {
      return {
        rhoObj: rhoObj, rhoLiquid: 0, ratio: Infinity, fEq: 0,
        relation: 'vacuum', verdict: 'fall',
        verdictText: '无浮力 · 自由下落至槽底'
      };
    }
    var ratio = rhoObj / rhoLiquid;
    var diff = Math.abs(rhoObj - rhoLiquid) / rhoLiquid;
    if (diff <= CONST.EQUAL_TOL) {
      return {
        rhoObj: rhoObj, rhoLiquid: rhoLiquid, ratio: ratio, fEq: 1,
        relation: 'equal', verdict: 'suspend',
        verdictText: '密度相等 · 完全浸没悬浮'
      };
    }
    if (rhoObj < rhoLiquid) {
      return {
        rhoObj: rhoObj, rhoLiquid: rhoLiquid, ratio: ratio,
        fEq: clamp(ratio, 0, 1), relation: 'less', verdict: 'float',
        verdictText: '部分浸没漂浮 · 约 ' + (clamp(ratio, 0, 1) * 100).toFixed(1) + '% 浸入'
      };
    }
    return {
      rhoObj: rhoObj, rhoLiquid: rhoLiquid, ratio: ratio, fEq: 1,
      relation: 'greater', verdict: 'sink',
      verdictText: '完全浸没仍下沉 · 触底'
    };
  }

  /** 切换材质时按模式联动计算 m / V */
  function modeParams(mode, rho, currentM, currentV) {
    if (mode === 'sameV') {
      var V1 = CONST.SAME_V;
      return { m: rho * V1, V: V1 };
    }
    if (mode === 'sameM') {
      var m1 = CONST.SAME_M;
      return { m: m1, V: m1 / rho };
    }
    var V2 = currentV > 0 ? currentV : CONST.SAME_V;
    return { m: rho * V2, V: V2 };
  }

  /**
   * 单步竖直运动（半隐式欧拉，屏幕坐标向下为正）
   * p: {d, vy}；geom: {a, hAbove, hLiq}；env: {rhoObj, rhoLiquid, vacuum}
   * 返回 {d, vy, f, ay, bottomContact, topContact}
   */
  function stepPhysics(p, geom, env, dt) {
    var a = geom.a;
    var fGeom = submersionFraction(p.d, a);
    // 真空中没有液体，也就不存在「浸没 / 排开体积」这一概念；对外恒返回 0，
    // 避免把几何位置误读成浸没比例。
    var f = env.vacuum ? 0 : fGeom;
    var rhoL = env.vacuum ? 0 : env.rhoLiquid;
    var damp = env.vacuum ? CONST.DAMP_VACUUM : CONST.DAMP_WATER;
    var buoyRatio = env.rhoObj > 0 ? (fGeom * rhoL / env.rhoObj) : 0;

    // a_y = g·(1 − ρ液·f / ρ物) − c·v ；ρ液 = 0 时退化为纯自由落体
    var ay = CONST.G_PX * (1 - buoyRatio) - damp * p.vy;
    var vy = p.vy + ay * dt;
    var d = p.d + vy * dt;

    var dMax = geom.hLiq - a / 2;
    var dMin = -geom.hAbove + a / 2 + 2;
    var bottom = false, top = false;
    if (d > dMax) { d = dMax; if (vy > 0) vy = 0; bottom = true; }
    if (d < dMin) { d = dMin; if (vy < 0) vy = 0; top = true; }

    return { d: d, vy: vy, f: f, fGeom: fGeom, ay: ay, bottomContact: bottom, topContact: top };
  }

  /**
   * 由运动学量推导当前状态（实时观测，不使用预测结论）
   * 返回 {key, label, note, moving}
   */
  function deriveState(phase, p, pred, lastStep) {
    if (phase === 'dragging') {
      return { key: 'dragging', label: '拖动中', note: '松手后按浮力规律继续运动', moving: false };
    }
    if (phase === 'ready') {
      return { key: 'ready', label: '待释放', note: '可拖动定位，按 D 释放', moving: false };
    }
    var velSettled = Math.abs(p.vy) < CONST.SETTLE_V;
    // 悬浮 / 漂浮要求合力也接近零；触底则由槽底法向支撑力平衡，
    // 此时净加速度仍向下，不能拿 ay 当静止判据。
    var settled = velSettled && Math.abs(lastStep.ay) < CONST.SETTLE_A;
    if (pred.relation === 'vacuum') {
      if (lastStep.bottomContact && velSettled) {
        return { key: 'bottomed', label: '已触底', note: '真空中仅受重力，停在槽底', moving: false };
      }
      return { key: 'falling', label: '自由下落', note: '无液体 → 无排开体积 → 无浮力', moving: true };
    }
    if (lastStep.bottomContact && velSettled && pred.relation === 'greater') {
      return { key: 'bottomed', label: '已触底', note: '槽底支撑力平衡了剩余重力', moving: false };
    }
    if (settled && pred.relation === 'equal' && lastStep.f > 0.98) {
      return { key: 'suspended', label: '悬浮', note: '完全浸没，浮力恰等于重力', moving: false };
    }
    if (settled && pred.relation === 'less' && lastStep.f > 0) {
      return { key: 'floating', label: '漂浮', note: '部分浸没，浮力与重力平衡', moving: false };
    }
    if (p.vy < -CONST.SETTLE_V) {
      return { key: 'rising', label: '上浮中', note: '暂时状态 · 请区分右侧平衡预测', moving: true };
    }
    return { key: 'sinking', label: '下沉中', note: '暂时状态 · 请区分右侧平衡预测', moving: true };
  }

  return {
    MATERIALS: MATERIALS, LIQUIDS: LIQUIDS, MODES: MODES,
    LIMITS: LIMITS, CONST: CONST,
    clamp: clamp, density: density,
    sliderToValue: sliderToValue, valueToSlider: valueToSlider,
    validateNumber: validateNumber, cubeSize: cubeSize,
    submersionFraction: submersionFraction, predict: predict,
    modeParams: modeParams, stepPhysics: stepPhysics, deriveState: deriveState,
    materialByKey: function (k) { return MATERIALS.filter(function (x) { return x.key === k; })[0] || null; },
    liquidByKey: function (k) { return LIQUIDS.filter(function (x) { return x.key === k; })[0] || null; }
  };
});
