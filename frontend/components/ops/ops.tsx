"use client";

import { useReloadNotice, useUser } from "@/components/shell";
import { Empty } from "@/components/state";
import { useApi } from "@/lib/use-api";
import { BlockedLog } from "./blocked-log";
import { Evaluations } from "./evaluations";
import { Imports } from "./imports";
import { Training } from "./training";

/** 메뉴를 숨기는 것은 편의일 뿐이다. 권한은 백엔드가 요청마다 확인한다. */
export function Ops() {
  return useUser().role === "admin" ? (
    <Sections />
  ) : (
    <Empty title="관리자만 볼 수 있는 화면입니다">
      <p>데이터 적재, 모델 학습과 평가는 관리자 계정으로 로그인해야 합니다.</p>
    </Empty>
  );
}

function Sections() {
  const reloadNotice = useReloadNotice();
  const blocked = useApi("/api/admin/query-runs", { query: { blocked: true } });
  return (
    <>
      <div className="page-head">
        <h1>AI 검증·운영</h1>
      </div>
      <div className="content">
        <Imports onFinish={reloadNotice} />
        <Training />
        <Evaluations onFinish={blocked.reload} />
        <BlockedLog state={blocked} />
      </div>
    </>
  );
}
