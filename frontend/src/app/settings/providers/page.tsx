import { redirect } from "next/navigation";

export default function ProvidersRedirect() {
  redirect("/settings?tab=providers");
}
