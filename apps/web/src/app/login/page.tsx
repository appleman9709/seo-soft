import { ManagedLogin } from "../../components/managed-login";
import { managedLogin } from "../../lib/identity";
import { getWebConfig } from "../../lib/config";
import { copy, language } from "../../lib/identity-copy";
import { login } from "../workspaces/actions";

export const dynamic = "force-dynamic";

export default async function Login({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const params = await searchParams;
  const lang = language(params.lang);
  const t = copy[lang];
  return <main lang={lang}>
    <a href={lang === "ru" ? "/login?lang=en" : "/login?lang=ru"}>{lang === "ru" ? "English" : "Русский"}</a>
    <h1>{t.login}</h1>{!managedLogin && <p>{t.mock}</p>}
    {params.error === "logout" ? <p role="alert">{lang === "ru" ? "Cookie удалена. Сервер не подтвердил завершение сессии." : "Cookie removed. The server did not confirm session revocation."}</p> : params.error ? <p role="alert">{t.error}</p> : null}
    {managedLogin ? <ManagedLogin lang={lang} /> : getWebConfig().devAuthEnabled ? <form action={login}>
      <input type="hidden" name="lang" value={lang} />
      <label>{t.login}<select name="account"><option value="owner">{t.owner}</option><option value="colleague">{t.colleague}</option></select></label>
      <button type="submit">{t.login}</button>
    </form> : <p>{t.disabled}</p>}
  </main>;
}
