export const copy = {
  ru: {
    next: "Следующая страница",
    title: "Проекты", mock: "Локальный mock-вход · синтетические аккаунты", disabled: "Локальный вход отключён. Для разработки задайте SEO_DEV_AUTH_ENABLED=true и перезапустите приложения.",
    login: "Войти", logout: "Выйти", owner: "Аккаунт owner", colleague: "Аккаунт colleague",
    workspace: "Рабочее пространство", project: "Проект", select: "Открыть", name: "Название", timezone: "Часовой пояс",
    createWorkspace: "Создать пространство", createProject: "Создать проект", url: "Основной URL", locale: "Язык контента",
    empty: "Проектов пока нет или доступ не назначен.", emptyWorkspace: "Доступных пространств пока нет.",
    error: "Операция не выполнена. Проверьте доступ и данные, затем повторите.", unavailable: "Сервис недоступен. Повторите позже.",
    status: "Статус", budget: "Месячный лимит, USD", settings: "Настройки проекта", domains: "Домены", markets: "Рынки",
    unverified: "Не подтверждён", verified: "Подтверждён", addDomain: "Добавить домен", hostname: "Домен", scope: "Тип домена",
    owned: "Собственный", competitor: "Конкурент", verify: "Проверить DNS TXT", proof: "TXT-запись", source: "Источник: сохранённые настройки проекта",
  },
  en: {
    next: "Next page",
    title: "Projects", mock: "Local mock sign-in · synthetic accounts", disabled: "Local sign-in is disabled. Set SEO_DEV_AUTH_ENABLED=true for development and restart the apps.",
    login: "Sign in", logout: "Sign out", owner: "Owner account", colleague: "Colleague account",
    workspace: "Workspace", project: "Project", select: "Open", name: "Name", timezone: "Time zone",
    createWorkspace: "Create workspace", createProject: "Create project", url: "Primary URL", locale: "Content locale",
    empty: "No projects yet, or access has not been assigned.", emptyWorkspace: "No accessible workspaces yet.",
    error: "The operation failed. Check your access and input, then try again.", unavailable: "Service unavailable. Try again later.",
    status: "Status", budget: "Monthly limit, USD", settings: "Project settings", domains: "Domains", markets: "Markets",
    unverified: "Unverified", verified: "Verified", addDomain: "Add domain", hostname: "Domain", scope: "Domain type",
    owned: "Owned", competitor: "Competitor", verify: "Verify DNS TXT", proof: "TXT record", source: "Source: saved project settings",
  },
} as const;

export function language(value: unknown): "ru" | "en" { return value === "en" ? "en" : "ru"; }
