"use client";
import { useState, type FormEvent } from "react";
import { Check, LogOut } from "lucide-react";
import { Protected, useSession } from "../ui/workspace";
import { api, dateOf, nameOf, problem, type User } from "../lib/api";
import { Notice } from "../ui/common";

export default function Page() {
  return (
    <Protected>
      <Settings />
    </Protected>
  );
}
function Settings() {
  const { user, update, logout } = useSession();
  const [name, setName] = useState(user.display_name || ""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [saved, setSaved] = useState(false);
  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setSaved(false);
    setError("");
    try {
      const updated = await api<User>("/auth/me", "PATCH", { display_name: name.trim() });
      update(updated);
      setName(updated.display_name || "");
      setSaved(true);
    } catch (e) {
      setError(problem(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <header className="heading">
        <h1>个人设置</h1>
      </header>
      <div className="settings panel">
        <div className="row">
          <span className="avatar">{nameOf(user)[0]}</span>
          <div className="truncate">
            <h2>{nameOf(user)}</h2>
            <p>加入于 {dateOf(user.created_at)}</p>
          </div>
        </div>
        <form onSubmit={save}>
          <label className="field">
            邮箱地址
            <input value={user.email} disabled />
          </label>
          <label className="field">
            昵称
            <input
              maxLength={100}
              required
              disabled={busy}
              value={name}
              placeholder="输入显示名称"
              onChange={(e) => {
                setName(e.target.value);
                setSaved(false);
              }}
            />
          </label>
          <Notice error={error} />
          <div className="row">
            <button
              className="btn primary"
              disabled={busy || !name.trim() || name.trim() === user.display_name}
            >
              {busy ? "保存中…" : "保存更改"}
            </button>
            {saved && (
              <span role="status" className="success">
                <Check size={16} />
                已保存
              </span>
            )}
          </div>
        </form>
        <button className="btn" onClick={logout}>
          <LogOut />
          退出当前账号
        </button>
      </div>
    </>
  );
}
