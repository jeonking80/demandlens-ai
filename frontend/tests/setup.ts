import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// jsdom에는 크기가 없어 차트 그림은 그려지지 않는다. 차트의 값은 "표로 보기"로 확인한다.
afterEach(cleanup);
