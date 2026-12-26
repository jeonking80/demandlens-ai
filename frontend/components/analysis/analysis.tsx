"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";
import { ApiError, post, type Schemas } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { Answer, Refusal } from "./answer";
import { firstChoice, ModelPicker } from "./model-picker";

// 개발용 평가 문항에서 골랐다. 최종 평가 문항은 평가 전에 어떤 모델에도 보내면 안 되므로 여기에 쓰지 않는다.
export const EXAMPLES = [
  "이번 주 판매량이 지난주보다 20% 이상 증가한 품목",
  "최근 4주 판매량 상위 10개 품목",
  "품목 22384의 최근 8주 주별 판매량",
  "다음 주 예상 판매량 상위 5개 품목",
];

type State =
  | { step: "idle" }
  | { step: "running"; question: string; option: string }
  | { step: "answered"; question: string; response: Schemas["AnalysisResponse"] }
  | { step: "refused"; question: string; error: ApiError }
  | { step: "cancelled"; question: string };

export function Analysis() {
  const router = useRouter();
  const options = useApi("/api/llm/options");
  const [chosen, setChosen] = useState<string>();
  const [question, setQuestion] = useState("");
  const [state, setState] = useState<State>({ step: "idle" });
  const request = useRef<AbortController>(null);
  const running = state.step === "running";
  const selected = options.data?.find((option) => option.name === chosen) ?? firstChoice(options.data ?? []);

  // 다른 화면으로 가면 추론도 멈춘다. 한 번에 하나만 처리하므로 남겨 두면 다음 질문이 기다려야 한다.
  useEffect(() => () => request.current?.abort(), []);

  async function ask(event: FormEvent) {
    event.preventDefault();
    const asked = question.trim();
    if (running || !selected || !asked) return;
    const controller = new AbortController();
    request.current = controller;
    setChosen(selected.name); // 처리하는 동안 상태가 바뀌어도 다른 모델로 넘어가지 않는다
    setState({ step: "running", question: asked, option: selected.name });
    try {
      const body = { question: asked, option: selected.name } satisfies Schemas["Query"];
      const response = await post<Schemas["AnalysisResponse"]>("/api/analysis/query", body, controller.signal);
      if (!controller.signal.aborted) setState({ step: "answered", question: asked, response });
    } catch (error) {
      if (controller.signal.aborted) return;
      if (error instanceof ApiError && error.status === 401) return router.replace("/login");
      const failure = error instanceof ApiError ? error : new ApiError(0, "UNEXPECTED", String(error));
      setState({ step: "refused", question: asked, error: failure });
      if (failure.code === "LLM_UNAVAILABLE") options.reload();
    }
  }

  function cancel() {
    request.current?.abort();
    if (running) setState({ step: "cancelled", question: state.question });
  }

  function submitOnEnter(event: KeyboardEvent<HTMLTextAreaElement>) {
    // 한글을 조합하는 중에 누른 Enter는 글자를 확정하는 것이다.
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    event.currentTarget.form?.requestSubmit();
  }

  return (
    <>
      <div className="page-head">
        <h1>AI 데이터 분석</h1>
        <p className="note">질문을 적으면 모델이 SQL을 만들고, 서버가 검사한 뒤 실제 데이터에서 조회합니다.</p>
      </div>
      <div className="content">
        <form className="card ask" onSubmit={ask}>
          <label>
            질문
            <textarea
              rows={2}
              maxLength={500}
              value={question}
              placeholder="예: 최근 4주 판매량 상위 10개 품목"
              onChange={({ target }) => setQuestion(target.value)}
              onKeyDown={submitOnEnter}
            />
          </label>
          <div className="examples" role="group" aria-label="예시 질문">
            {EXAMPLES.map((example) => (
              <button key={example} type="button" className="button" onClick={() => setQuestion(example)}>
                {example}
              </button>
            ))}
          </div>
          <ModelPicker options={options} selected={selected} disabled={running} onSelect={setChosen} />
          <div>
            <button type="submit" className="button primary" disabled={running || !selected || !question.trim()}>
              질문하기
            </button>
          </div>
        </form>
        {state.step === "running" && <Progress {...state} onCancel={cancel} />}
        {state.step === "answered" && <Answer {...state} />}
        {state.step === "refused" && <Refusal {...state} />}
        {state.step === "cancelled" && (
          <p className="card" role="status">
            취소했습니다: {state.question}
          </p>
        )}
      </div>
    </>
  );
}

function Progress({ question, option, onCancel }: { question: string; option: string; onCancel: () => void }) {
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    const started = Date.now();
    const timer = setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 250);
    return () => clearInterval(timer);
  }, []);
  return (
    <section className="card progress" aria-label="처리 중">
      <span className="spinner" aria-hidden="true" />
      <div>
        <p role="status">답을 만드는 중입니다: {question}</p>
        <p className="note">
          <span role="timer">{elapsed}초 지남</span>
          {option === "local_router" && ". CPU에서 실행하는 모델이라 몇 분 걸릴 수 있습니다."}
        </p>
      </div>
      <button type="button" className="button" onClick={onCancel}>
        취소
      </button>
    </section>
  );
}
