# 第二轮工作区精修证据（2026-11-05）

- dark-logo-cold-start.png：等待图片实际加载并结束常规入场动画后的深色首页；Logo存在。
- dark-logo-after-navigation.png：访问资料、蓝图、图谱、设置和文稿再返回首页，Logo仍可见。
- materials-empty-{light,dark}-{1440,390}.png：空资料库主区、就地创建入口与浅深色对比度。
- documents-empty-{light,dark}-{1440,390}.png：文稿起步说明与目录展开入口。
- red.log：最初6个聚焦用例中5失败、1通过（失败状态保护已存在）。
- clear-red.log：清除筛选后应真实重查并恢复列表，先确认失败。
- mobile-directory-red.log：桌面2通过、手机2失败；展开目录遮住header，pointer interception阻止收起。
- focused-final.log：129 passed。
- unit-final.log：1797 passed / 168文件（最终正文包含块修正后）。
- build-final.log：最终typecheck/build与398份源码摘要通过。
- final-browser-final.log：最终23 passed；覆盖新空状态、深色Logo、目录几何/收起点击、阅读栏、草稿存活、错误恢复、触控与懒加载。
- browser.log：初版扩大回归38 passed / 4 failed；新增用例首次使用了不匹配实际可访问名的「资料名称」，更正为可见标签「名称」后继续找到并修复了上述手机覆盖问题。

全部浏览器仅使用临时vault/临时项目。新空状态入口未发送资料或章节写请求；未调用真实模型、改作者数据、操作Git index或重打桌面包。旧截图不覆盖，最终截图为同名最新版。
