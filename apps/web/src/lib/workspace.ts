/** Local package wiring; API schemas will be generated from OpenAPI. */
import contractsPackage from "@seo-optimus/contracts/package.json" with { type: "json" };

export const contractsPackageName: string = contractsPackage.name;
