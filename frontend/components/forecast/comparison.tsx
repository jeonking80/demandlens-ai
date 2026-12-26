import type { Schemas } from "@/lib/api";
import { percent } from "@/lib/format";
import { algorithmName } from "@/lib/models";

type Model = Schemas["ComparedModel"];
const ROLES = { ml_candidate: "ML 후보", baseline_candidate: "기준 후보" };
const ratio = (value: number | null) => (value === null ? "계산 불가" : `${(value * 100).toFixed(1)}%`);

function decision(model: Model) {
  if (model.is_active) return <strong>채택 중</strong>;
  if (model.is_eligible) return "채택 가능";
  return model.selection_role ? "자격 미달" : "후보 아님";
}

export function Comparison({ models }: { models: Model[] }) {
  return (
    <section className="card" aria-labelledby="comparison-title">
      <div className="card-head">
        <div>
          <h2 id="comparison-title">후보 모델 비교</h2>
          <p className="note">분석 대상 품목 전체의 성적입니다. 고른 품목만의 성적이 아닙니다.</p>
        </div>
      </div>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th scope="col" rowSpan={2}>모델</th>
              <th scope="col" rowSpan={2}>역할</th>
              <th scope="colgroup" colSpan={3} className="number">검증 구간</th>
              <th scope="colgroup" colSpan={3} className="number">테스트 구간</th>
              <th scope="col" rowSpan={2}>채택</th>
            </tr>
            <tr>
              {["검증", "테스트"].flatMap((period) =>
                ["MAE", "WAPE", "Bias"].map((name) => (
                  <th key={period + name} scope="col" className="number">
                    {name}
                  </th>
                )),
              )}
            </tr>
          </thead>
          <tbody>
            {models.map((model) => (
              <tr key={model.run_id}>
                <th scope="row">
                  {algorithmName(model.algorithm)} <span className="sku">run_id {model.run_id}</span>
                </th>
                <td>{model.selection_role ? ROLES[model.selection_role] : "–"}</td>
                {[model.validation, model.test].flatMap((metrics, index) => [
                  <td key={`mae${index}`} className="number">{metrics.mae.toFixed(1)}개</td>,
                  <td key={`wape${index}`} className="number">{ratio(metrics.wape)}</td>,
                  <td key={`bias${index}`} className="number">
                    {percent(metrics.bias === null ? null : metrics.bias * 100)}
                  </td>,
                ])}
                <td>{decision(model)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="hints note">
        <li>검증 구간은 모델을 고를 때 쓴 기간이고, 테스트 구간은 고른 뒤에 확인만 한 가장 최근 기간입니다.</li>
        <li>MAE는 한 주 예측이 평균 몇 개 빗나갔는지, WAPE는 전체 판매량에 비해 얼마나 빗나갔는지입니다. 둘 다 작을수록 좋습니다.</li>
        <li>Bias가 음수면 실제보다 적게, 양수면 많게 예측한 것입니다.</li>
        <li>ML 후보는 검증과 테스트 WAPE가 모두 기준 후보보다 작아야 채택할 수 있습니다.</li>
      </ul>
    </section>
  );
}
