import { afterEach, expect, test, vi } from "vitest";
import type { CyberWorkspaceSnapshot } from "./types";
import { localizeSnapshot, selectLanguage, tr } from "./locale";
import { formatRelativeAge } from "./cyberWorkspace";

afterEach(() => { selectLanguage("zh"); vi.unstubAllGlobals(); });

test("English UI and sample data keep live content verbatim", () => {
  const store = new Map<string,string>();
  vi.stubGlobal("localStorage", { setItem: store.set.bind(store), getItem: store.get.bind(store) });
  const snapshot = {group_label:"常驻团队", task_summary:"整理版本发布清单。", project_name:"地图引擎"} as unknown as CyberWorkspaceSnapshot;
  selectLanguage("en");
  expect(document.documentElement.lang).toBe("en");
  expect(localStorage.getItem("cw-language")).toBe("en");
  expect(formatRelativeAge(121)).toBe("2m ago");
  expect(localizeSnapshot(snapshot,true)).toMatchObject({project_name:"Maps",group_label:"Residents"});
  expect(localizeSnapshot(snapshot,false)).toMatchObject({project_name:"地图引擎",task_summary:"整理版本发布清单。"});
  selectLanguage("zh");
  expect(tr("工位消息","Messages")).toBe("工位消息");
  expect(localizeSnapshot(snapshot,true)).toBe(snapshot);
});
