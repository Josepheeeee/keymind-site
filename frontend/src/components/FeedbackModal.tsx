import { useState } from "react";
import { useTask, useView } from "../app/store";
import { id } from "../services/api";
import { Overlay } from "./ConfirmDialog";
import type { FeedbackKind } from "../features/catalog/types";
export function FeedbackModal() {
  const {
    view: { feedback },
    post,
    display,
    warn,
  } = useView();
  const { temporary } = useTask();
  const [submissionId, renew] = useState(id);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState(false);
  if (!feedback || temporary) return null;
  const close = () => display({ feedback: undefined });
  return (
    <Overlay title="反馈资料" close={close}>
      <h3>反馈资料 · {feedback.versionId}</h3>
      <form
        className="grid gap-3 mt-4"
        onChange={() => {
          setError(false);
          renew(id());
        }}
        onSubmit={async (event) => {
          event.preventDefault();
          setError(false);
          const data = new FormData(event.currentTarget);
          setSending(true);
          try {
            const receipt = await post("feedback", {
              submissionId,
              versionId: feedback.versionId,
              kind: data.get("kind") as FeedbackKind,
              detail: data.get("detail"),
            });
            close();
            warn("已提交待核验 · " + receipt.submissionId);
          } catch {
            setError(true);
          } finally {
            setSending(false);
          }
        }}
      >
        <select
          disabled={sending}
          aria-label="反馈类型"
          name="kind"
          defaultValue={feedback.kind}
        >
          <option value="missing">缺录音补录</option>
          <option value="playback">播放异常</option>
          <option value="correction">资料纠错</option>
        </select>
        <textarea
          disabled={sending}
          aria-label="问题说明"
          name="detail"
          maxLength={500}
          placeholder="请描述问题，请勿填写个人信息"
          required
        />
        {error && <p role="alert">未提交，请重试</p>}
        <button className="accent" disabled={sending}>
          提交反馈
        </button>
      </form>
    </Overlay>
  );
}
