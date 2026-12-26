const ALGORITHMS: Record<string, string> = {
  naive_last_week: "직전 주 판매량",
  moving_avg_4w: "4주 이동평균",
  lightgbm: "LightGBM",
  xgboost: "XGBoost",
};
export const algorithmName = (algorithm: string) => ALGORITHMS[algorithm] ?? algorithm;

/** 실제보다 10% 넘게 적게 예측하면 경고한다. 실제 판매량 합이 0이면 Bias가 없다. */
export const underforecasts = (bias: number | null) => bias !== null && bias < -0.1;
