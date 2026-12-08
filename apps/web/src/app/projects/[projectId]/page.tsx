import { redirect } from "next/navigation";
import { uuid } from "../../../lib/jobs";
import { language } from "../../../lib/identity-copy";
export default async function Project({ params, searchParams }: { params: Promise<{ projectId: string }>; searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { projectId } = await params;
  redirect(uuid.test(projectId) ? `/projects/${projectId}/overview?lang=${language((await searchParams).lang)}` : "/workspaces");
}
