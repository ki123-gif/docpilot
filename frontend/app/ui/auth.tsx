import { useState, type FormEvent } from "react";
import Link from "next/link";
import {
  ArrowRight,
  Mail,
  LockKeyhole,
  Eye,
  EyeOff,
  LoaderCircle,
  UserRound,
  CircleHelp,
  CheckCircle2,
} from "lucide-react";
import { api, problem } from "../lib/api";
import { Brand, Modal, Notice } from "./common";
import { Landscape, driftPlane, resetPlane } from "./landscape";
import { ProductPreview } from "./product-preview";

export default function Auth({ register }: { register: boolean }) {
  const [caps, setCaps] = useState(false);
  const [length, setLength] = useState(0);
  const passwordId = register ? "register-password" : "login-password";
  const [visible, toggle] = useState(false),
    [error, setError] = useState(""),
    [pending, setPending] = useState(false),
    [help, setHelp] = useState(false);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const email = String(form.get("email")).trim(),
      password = String(form.get("password"));
    let created = false;
    setError("");
    setPending(true);
    try {
      if (register) {
        const display_name = String(form.get("name")).trim() || null;
        await api("/auth/register", "POST", { email, password, display_name });
        created = true;
      }
      await api("/auth/login", "POST", new URLSearchParams({ username: email, password }));
      new BroadcastChannel("docpilot:session").postMessage("login");
      window.location.replace("/");
    } catch (e) {
      setError(created ? "账号已创建，请使用新账号登录。" : problem(e));
      setPending(false);
    }
  }
  return (
    <main className="auth">
      <section className="auth-panel">
        <Brand />
        <div className="auth-main">
          <h1>{register ? "创建账号" : "欢迎回来"}</h1>
          <p>
            {register ? "注册 DocPilot，创建你的第一个知识库。" : "登录 DocPilot，继续探索你的知识库。"}
          </p>
          <form onSubmit={submit}>
            {register && (
              <label className="field">
                昵称 <small>选填</small>
                <span className="input">
                  <UserRound />
                  <input name="name" placeholder="你的昵称" maxLength={100} autoComplete="nickname" />
                </span>
              </label>
            )}
            <label className="field">
              邮箱地址
              <span className="input">
                <Mail />
                <input
                  type="email"
                  required
                  maxLength={255}
                  name="email"
                  placeholder="请输入邮箱地址"
                  autoComplete="email"
                />
                <CheckCircle2 className="valid-email" size={16} aria-hidden="true" />
              </span>
            </label>
            <div className="field">
              <label htmlFor={passwordId}>密码</label>
              <div className="input">
                <LockKeyhole />
                <input
                  id={passwordId}
                  type={visible ? "text" : "password"}
                  name="password"
                  placeholder={register ? "8 至 128 个字符" : "请输入密码"}
                  minLength={register ? 8 : 1}
                  maxLength={128}
                  autoComplete={register ? "new-password" : "current-password"}
                  onKeyDown={(e) => setCaps(e.getModifierState("CapsLock"))}
                  onKeyUp={(e) => setCaps(e.getModifierState("CapsLock"))}
                  onBlur={() => setCaps(false)}
                  onInput={(e) => { if (register) setLength(e.currentTarget.value.length); }}
                  required
                />
                <button
                  type="button"
                  className="icon"
                  onClick={() => toggle(!visible)}
                  aria-label={visible ? "隐藏密码" : "显示密码"}
                >
                  {visible ? <EyeOff /> : <Eye />}
                </button>
              </div>
              {(register || caps) && <div className="auth-hint" aria-live="polite">
                {caps && <span>大写锁定已开启</span>}
                {register && <small className={length >= 8 ? "met" : ""}>
                  {length >= 8 ? "已满足长度要求" : length ? "还需 " + (8 - length) + " 个字符" : "至少 8 个字符"}
                </small>}
              </div>}
            </div>
            <Notice error={error} />
            <button disabled={pending} className="btn primary submit">
              {register ? "注册并登录" : "登录"}
              {pending ? <LoaderCircle className="spin" /> : <ArrowRight />}
            </button>
          </form>
          <div className="switch">
            {register ? "已有账号？" : "还没有账号？"}{" "}
            <Link href={register ? "/login" : "/register"}>{register ? "直接登录" : "立即注册"}</Link>
          </div>
        </div>
        <footer>
          <span>© 2026 DocPilot</span>
          <button onClick={() => setHelp(true)}>
            <CircleHelp size={15} />
            使用帮助
          </button>
        </footer>
      </section>
      <aside className="cover" onPointerMove={driftPlane} onPointerLeave={resetPlane}>
        <Landscape />
        <ProductPreview />
      </aside>
      {help && (
        <Modal title="使用帮助" close={() => setHelp(false)}>
          <div className="help">
            <h3>第一次使用</h3>
            <p>
              用邮箱和至少 8 个字符的密码注册。登录后，先新建知识库，再上传 PDF、Word、TXT、Markdown 或 PNG/JPEG 图片。
            </p>
            <h3>如何查看答案出处？</h3>
            <p>进入「智能问答」，选择知识库并发送问题。点击回答下方的文件名，即可查看对应页或段落的原文。</p>
            <h3>无法登录</h3>
            <p>请确认已注册、邮箱和密码正确，并检查本地 API 与数据库是否正在运行。</p>
          </div>
        </Modal>
      )}
    </main>
  );
}
