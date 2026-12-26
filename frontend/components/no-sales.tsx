import { useUser } from "./shell";
import { Empty } from "./state";

export function NoSales() {
  return (
    <Empty title="아직 판매 데이터가 없습니다">
      <p>
        {useUser().role === "admin"
          ? "AI 검증·운영 화면에서 원본 파일을 적재하면 이 화면에 판매 현황이 나타납니다."
          : "관리자가 판매 데이터를 적재하면 이 화면에 판매 현황이 나타납니다."}
      </p>
    </Empty>
  );
}
