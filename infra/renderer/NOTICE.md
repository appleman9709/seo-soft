# Seccomp profile attribution

[seccomp_profile.json](./seccomp_profile.json) is adapted from Microsoft Playwright
v1.65.1 [official profile](https://github.com/microsoft/playwright/blob/v1.65.1/utils/docker/seccomp_profile.json).
It is distributed under [Apache-2.0](./LICENSE.playwright).

Local modification: allow `chroot` inside the Chromium user namespace when all
container capabilities are dropped. The outer non-root container gets no added
capability, network, host mount or Docker socket. Chromium sandbox remains required.
