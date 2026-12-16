import assert from "node:assert/strict";
import { afterEach, mock, test } from "node:test";
import { createOperationalClient } from "@seo-optimus/contracts/client";
import { cookieName, finishGoogle, googleOrigin, startGoogle, listGrants, revokeGrant } from "./google-bff.ts";

const project = "11111111-1111-4111-8111-111111111111";
const origin = "https://app.example.com";
const cookie = project + "." + "x".repeat(43);
const params = new URLSearchParams({code:"synthetic",state:"y".repeat(43)});
const back = "/projects/" + project + "/settings";
const client = createOperationalClient(18000);
afterEach(() => { mock.restoreAll(); });

await test("HTTPS only; relay only scoped secure cookie and Google target", async () => {
  assert.equal(googleOrigin("http://app.example.com"), null);
  assert.equal(googleOrigin(origin + "/path"), null);
  assert.equal(googleOrigin(origin), origin);
  let target = "https://accounts.google.com/o/oauth2/v2/auth?redirect_uri=" + origin + "/oauth/gsc/callback";
  mock.method(globalThis,"fetch",() => Promise.resolve(Response.json({authorization_url:target},
    {headers:{"set-cookie":cookieName + "=" + cookie + "; Domain=example.com"}})));
  const result = await startGoogle(client,project,origin);
  assert.equal(result.status,200);
  assert.equal(result.headers.get("set-cookie"),cookieName+"="+cookie+"; Path=/; Max-Age=600; Secure; HttpOnly; SameSite=Lax");
  target = target.replace("accounts.google.com","evil.example.com");
  assert.equal((await startGoogle(client,project,origin)).status,502);
});

await test("manual callback redirect, cookie isolation, no reflected secrets", async () => {
  let location = back;
  mock.method(globalThis,"fetch",(req: Request) => {
    assert.equal(req.redirect,"manual");
    assert.equal(req.headers.get("cookie"),cookieName+"="+cookie);
    assert.equal(new URL(req.url).searchParams.get("code"),"synthetic");
    return Promise.resolve(new Response(null,{status:303,headers:{location}}));
  });
  const result = await finishGoogle(client,params,cookie);
  assert.equal(result.headers.get("location"),back);
  assert.match(result.headers.get("set-cookie") ?? "",/Max-Age=0/);
  location = "https://example.com/?code=synthetic";
  assert.equal((await finishGoogle(client,params,cookie)).headers.get("location"),back+"?gsc_error=1");
});

await test("ambiguous callback or malformed cookies never reach API", async () => {
  const fetch = mock.method(globalThis,"fetch",() => {throw new Error();});
  const duplicate = new URLSearchParams(params);
  duplicate.append("code","other");
  await finishGoogle(client,duplicate,cookie);
  await finishGoogle(client,params,cookie+"; bad=1");
  assert.equal(fetch.mock.callCount(),0);
});

await test("grant list forwards cursor and exposes no private fields", async () => {
  const call = mock.method(globalThis, "fetch", (req: Request) => {
    assert.equal(new URL(req.url).searchParams.get("after"), project);
    return Promise.resolve(Response.json({items: [{id: project, status: "pending", secret: "synthetic"}], next_cursor: null}));
  });
  assert.equal(await listGrants(client, project, "bad"), null);
  assert.deepEqual(await listGrants(client, project, project), {items: [{id: project, status: "pending"}], next_cursor: null});
  assert.equal(call.mock.callCount(), 1);
});

await test("revocation is single-shot and accepts only the selected grant and final or quarantine state", async () => {
  let status = "quarantined";
  const call = mock.method(globalThis, "fetch", (req: Request) => {
    assert.equal(req.method, "DELETE");
    assert.equal(new URL(req.url).pathname, "/api/v1/projects/" + project + "/integrations/gsc/grants/" + project);
    return Promise.resolve(Response.json({id: project, status, secret: "synthetic"}));
  });
  assert.equal((await revokeGrant(client, project, "../")).status, 400);
  assert.deepEqual(await (await revokeGrant(client, project, project)).json(), {id: project, status});
  status = "active";
  assert.equal((await revokeGrant(client, project, project)).status, 502);
  assert.equal(call.mock.callCount(), 2);
});
