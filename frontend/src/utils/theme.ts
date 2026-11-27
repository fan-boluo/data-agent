/**
 * 项目主题色：按 appId 稳定映射到 5 套配色。
 * 首页项目卡片与聊天页签共用，保证同一项目颜色一致。
 */
export const projectThemeIndex = (appId?: string | number | null) => {
  const text = String(appId ?? '')
  let sum = 0
  for (let i = 0; i < text.length; i += 1) {
    sum += text.charCodeAt(i)
  }
  return sum % 5
}

/** 首页项目卡片主题类名 */
export const projectThemeClass = (appId?: string | number | null) =>
  `app-theme-${projectThemeIndex(appId)}`

/** 聊天页签主题类名 */
export const chatThemeClass = (appId?: string | number | null) =>
  `chat-theme-${projectThemeIndex(appId)}`
