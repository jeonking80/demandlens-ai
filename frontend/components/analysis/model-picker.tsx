import type { Schemas } from "@/lib/api";
import type { ApiState } from "@/lib/use-api";

type Option = Schemas["Option"];

const NAMES: Record<string, { label: string; place: string }> = {
  local_coder: { label: "Qwen2.5-Coder 14B", place: "로컬 GPU" },
  local_router: { label: "Qwen3 4B", place: "로컬 CPU, 오래 걸림" },
};
const STATUS: Record<Option["status"], string> = { ok: "사용 가능", down: "꺼져 있음", configured: "키 설정됨" };

/** 처음에는 켜져 있는 로컬 모델을 고른다. 외부 모델은 질문이 밖으로 나가므로 사용자가 직접 골라야 한다. */
export function firstChoice(options: Option[]): Option | undefined {
  const local = ["local_coder", "local_router"].flatMap((name) => options.find((option) => option.name === name) ?? []);
  return local.find((option) => option.status === "ok") ?? local[0];
}

export function ExternalWarning() {
  return (
    <p className="warning">
      질문, 뷰 구조와 지표 정의, 기준일과 조회 기간이 외부로 전송됩니다. 재시도할 때는 생성된 SQL과 오류 코드도
      전송되며, 조회 결과는 전송되지 않습니다.
    </p>
  );
}

type Props = { options: ApiState<Option[]>; selected?: Option; disabled: boolean; onSelect: (name: string) => void };

export function ModelPicker({ options, selected, disabled, onSelect }: Props) {
  return (
    <fieldset className="models" disabled={disabled}>
      <legend>모델</legend>
      {options.data ? (
        <>
          <div className="model-list">
            {options.data.map((option) => (
              <label key={option.name} className="model">
                <input
                  type="radio"
                  name="option"
                  checked={option.name === selected?.name}
                  onChange={() => onSelect(option.name)}
                />
                <span>
                  <strong>{NAMES[option.name]?.label ?? option.model}</strong>
                  <span className="note">
                    {NAMES[option.name]?.place ?? (option.is_external ? "외부 API" : "로컬")} · {STATUS[option.status]}
                  </span>
                </span>
              </label>
            ))}
            <button type="button" className="button" onClick={options.reload}>
              상태 새로 확인
            </button>
          </div>
          {!options.data.some((option) => option.is_external) && (
            <p className="note">외부 모델(Gemini)은 API 키가 없어 미설정입니다.</p>
          )}
          {selected?.is_external && (
            <ExternalWarning />
          )}
        </>
      ) : options.error ? (
        <p role="alert">
          모델 목록을 불러오지 못했습니다. {options.error.message}{" "}
          <button type="button" className="button" onClick={options.reload}>
            다시 시도
          </button>
        </p>
      ) : (
        <p className="note">모델 상태를 확인하는 중입니다</p>
      )}
    </fieldset>
  );
}
