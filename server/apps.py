"""Turns a server name into the app and the website it belongs to.
Anything that is not a known app becomes OTHER. Sites can be given to an app on the dashboard (learn)."""
from functools import lru_cache

OTHER = "Other websites and apps"
STREMIO, TORRENT, DEBRID = "Stremio", "Torrents", "Real-Debrid and similar"

# category -> app -> domains
CATALOG = {
"Video": {
    "YouTube": "youtube.com googlevideo.com ytimg.com youtu.be youtube-nocookie.com youtubei.googleapis.com youtube.googleapis.com ggpht.com",
    "Netflix": "netflix.com nflxvideo.net nflximg.net nflxso.net nflxext.com", "Shahid / MBC": "shahid.net mbc.net",
    "Watch It": "watchit.com", "OSN": "osn.com osnplus.com", "TOD / beIN": "tod.tv beinconnect.com beinsports.com",
    "Prime Video": "primevideo.com aiv-cdn.net pv-cdn.net amazonvideo.com aiv-delivery.net", "Disney+": "disneyplus.com dssott.com bamgrid.com disney-plus.net",
    "Twitch": "twitch.tv ttvnw.net jtvnw.net", "Kick": "kick.com", "Dailymotion": "dailymotion.com dmcdn.net", "Vimeo": "vimeo.com vimeocdn.com",
    "Crunchyroll": "crunchyroll.com vrv.co", "Viu": "viu.com", "Apple TV": "tv.apple.com",
    # only what Stremio itself runs: menus, pictures and well-known add-ons. Its video comes from elsewhere
    STREMIO: "strem.io stremio.com stremio.net strem.fun metahub.space strem.tech",
    "Plex": "plex.tv plex.direct plexapp.com", "Max / HBO": "hbomax.com max.com hbo.com", "Hulu": "hulu.com hulustream.com huluim.com", "Paramount+": "paramountplus.com cbsivideo.com", "Peacock": "peacocktv.com",
    "Tubi": "tubi.tv tubi.video", "Pluto TV": "pluto.tv", "Rakuten TV": "rakuten.tv", "Viki": "viki.com viki.io", "iQIYI": "iq.com iqiyi.com", "WeTV": "wetv.vip", "Bilibili": "bilibili.com bilibili.tv bilivideo.com hdslb.com biliapi.net",
    "Rumble": "rumble.com", "Odysee": "odysee.com", "STARZPLAY": "starzplay.com starzplayarabia.com", "Yango Play": "play.yango.com", "Weyyak": "weyyak.com weyyak.z5.com", "MUBI": "mubi.com", "Curiosity Stream": "curiositystream.com", "Nebula": "nebula.tv",
    "Roku": "roku.com", "IMDb": "imdb.com", "Trakt / TMDB": "trakt.tv themoviedb.org tmdb.org", "JW Player / Brightcove video": "jwplayer.com jwplatform.com jwpcdn.com brightcove.com brightcovecdn.com boltdns.net"},
"Torrents and downloads": {TORRENT: "bittorrent.com utorrent.com opentrackr.org qbittorrent.org", DEBRID: "real-debrid.com alldebrid.com debrid.it premiumize.me energycdn.com torbox.app tb-cdn.st tb-cdn.io debrid-link.com debrid-link.fr offcloud.com",
    "MediaFire": "mediafire.com", "File hosts": "gofile.io pixeldrain.com 1fichier.com rapidgator.net nitroflare.com uptobox.com wetransfer.com krakenfiles.com workupload.com", "Internet Archive": "archive.org"},
"Social and chat": {
    "WhatsApp": "whatsapp.net whatsapp.com wa.me", "Instagram": "instagram.com cdninstagram.com",
    "Facebook": "facebook.com fbcdn.net fbsbx.com facebook.net messenger.com fb.com",
    "TikTok": "tiktok.com tiktokcdn.com tiktokv.com ttwstatic.com byteoversea.com ibytedtos.com ibyteimg.com musical.ly tiktokcdn-eu.com tiktokcdn-us.com tiktokv.eu ttlivecdn.com",
    "Snapchat": "snapchat.com sc-cdn.net snapkit.com sc-gw.com sc-static.net", "X (Twitter)": "twitter.com x.com twimg.com t.co",
    "Telegram": "telegram.org t.me telegram.me", "Discord": "discord.com discord.gg discordapp.com discordapp.net discord.media",
    "Reddit": "reddit.com redd.it redditmedia.com redditstatic.com", "LinkedIn": "linkedin.com licdn.com", "Pinterest": "pinterest.com pinimg.com",
    "Threads": "threads.net threads.com", "Viber": "viber.com", "WeChat": "wechat.com weixin.qq.com", "LINE": "line.me line-scdn.net", "Bigo Live / Likee": "bigo.tv bigo.sg likee.video", "Kwai": "kwai.com kwai.net", "Signal": "signal.org", "imo": "imo.im",
    "Tumblr": "tumblr.com", "Quora": "quora.com quoracdn.net", "Bluesky": "bsky.app bsky.social bsky.network", "VK": "vk.com userapi.com vkuservideo.net vk.ru", "Medium": "medium.com", "Substack": "substack.com substackcdn.com", "BeReal": "bereal.com bereal.network", "Clubhouse": "clubhouse.com", "KakaoTalk": "kakao.com kakaocdn.net", "Lemon8": "lemon8-app.com", "Imgur": "imgur.com", "Giphy / Tenor": "giphy.com tenor.com tenor.co", "Patreon": "patreon.com patreonusercontent.com"},
"Calls and meetings": {"Zoom": "zoom.us zoom.com", "Google Meet": "meet.google.com meetings.googleapis.com", "Microsoft Teams": "teams.microsoft.com teams.live.com skype.com teams.cdn.office.net", "Webex": "webex.com wbx2.com", "Jitsi": "jitsi.net meet.jit.si", "Remote control": "anydesk.com teamviewer.com rustdesk.com parsec.app parsecgaming.com"},
"Music": {"Spotify": "spotify.com scdn.co spotifycdn.com", "Anghami": "anghami.com anghcdn.co", "SoundCloud": "soundcloud.com sndcdn.com", "Deezer": "deezer.com dzcdn.net", "Apple Music": "music.apple.com", "YouTube Music": "music.youtube.com", "Tidal": "tidal.com tidalhifi.com", "Shazam": "shazam.com", "Audible": "audible.com", "Radio and podcasts": "tunein.com radio.garden radiojar.com castbox.fm podbean.com pocketcasts.com", "Quran": "quran.com qurancdn.com mp3quran.net quranicaudio.com islamweb.net"},
"Games": {
    "Steam": "steampowered.com steamcontent.com steamstatic.com steamserver.net steamcommunity.com", "Epic / Fortnite": "epicgames.com epicgames.dev fortnite.com unrealengine.com",
    "PlayStation": "playstation.net playstation.com sonyentertainmentnetwork.com", "Xbox": "xboxlive.com xbox.com gamepass.com", "Roblox": "roblox.com rbxcdn.com",
    "PUBG": "pubgmobile.com igamecj.com pubg.com proximabeta.com", "Free Fire / Garena": "garena.com freefiremobile.com ggblueshark.com", "Riot Games": "riotgames.com leagueoflegends.com playvalorant.com riotcdn.net",
    "EA / FIFA": "ea.com origin.com", "Minecraft": "mojang.com minecraft.net minecraftservices.com", "Supercell": "supercell.com supercell.net clashofclans.com", "Nintendo": "nintendo.net nintendo.com", "Activision / COD": "activision.com callofduty.com battle.net blizzard.com",
    "Ubisoft": "ubisoft.com ubi.com", "Rockstar / GTA": "rockstargames.com", "GOG": "gog.com gog-statics.com", "Mobile Legends": "mobilelegends.com youngjoygame.com moontontech.com", "Genshin / HoYoverse": "hoyoverse.com mihoyo.com", "Chess": "chess.com lichess.org chesscomfiles.com", "King / Candy Crush": "king.com", "itch.io": "itch.io", "Curseforge / mods": "curseforge.com forgecdn.net modrinth.com nexusmods.com", "Unity games": "unity.com cloud.unity3d.com", "Playrix / other mobile games": "playrix.com zynga.com gameloft.com scopely.com miniclip.com voodoo.io", "Yalla Ludo": "yalla.live yallagame.com yallaludo.com"},
"Updates and app stores": {
    "Windows Update": "windowsupdate.com update.microsoft.com delivery.mp.microsoft.com do.dsp.mp.microsoft.com", "Google Play": "play.googleapis.com play.google.com gvt1.com android.clients.google.com",
    "Apple App Store / iOS updates": "mzstatic.com itunes.apple.com apps.apple.com updates.cdn-apple.com swcdn.apple.com appldnld.apple.com",
    "Samsung": "samsung.com samsungcloud.com samsungapps.com samsungdm.com samsungosp.com samsungqbe.com samsungcloudsolution.com samsungcloudsolution.net samsungcloudcdn.com samsungotn.net samsungrm.net samsungiotcloud.com smartthings.com internetat.tv samsungtifa.com samsungelectronics.com pavv.co.kr",
    "Samsung TV advertising": "samsungacr.com samsungads.com adgear.com", "LG": "lge.com lgtvsdp.com lgtvcommon.com lgsmartad.com lgappstv.com lgthinq.com", "Sony": "sony.net sony.com sonybivstatic.com", "TCL": "tcl.com tclclouds.com tcljd.com", "Hisense / VIDAA": "hisense.com vidaahub.com hismarttv.com",
    "HP": "hp.com hpsmart.com hpcloud.hp.com", "Dell": "dell.com dell.ca", "Asus": "asus.com", "Intel / AMD": "intel.com amd.com", "Epson / Canon": "epson.com epsonconnect.com canon.com", "Infinix / Tecno": "transsion.com transsion-os.com shalltry.com infinixmobility.com tecno-mobile.com palmplaystore.com aoneroom.com",
    "Vivo": "vivo.com vivoglobal.com vivo.com.cn", "OnePlus": "oneplus.com oneplus.net", "Honor": "hihonor.com hihonorcloud.com", "F-Droid / APK sites": "f-droid.org apkmirror.com apkpure.com apkpure.net uptodown.com aptoide.com", "Linux updates": "debian.org fedoraproject.org archlinux.org linuxmint.com flathub.org kernel.org", "Home devices": "tuya.com tuyaeu.com tuyaus.com ewelink.cc coolkit.cc tplinkcloud.com tp-link.com ezvizlife.com ezviz.com hik-connect.com hikvision.com dahuasecurity.com tapo.com philips-hue.com meethue.com", "Huawei": "hicloud.com dbankcloud.com dbankcdn.com huawei.com",
    "Xiaomi": "xiaomi.com miui.com mi.com xiaomi.net", "Lenovo": "lenovo.com lenovomm.com", "NVIDIA": "nvidia.com nvidiagrid.net geforce.com", "Oppo / Realme": "heytapmobi.com heytapmobile.com oppomobile.com realme.com", "Ubuntu": "ubuntu.com canonical.com snapcraft.io snapcraftcontent.com"},
"Cloud and backup": {"Google Photos / Drive": "photos.google.com photoslibrary.googleapis.com photosdata-pa.googleapis.com drive.google.com googleusercontent.com docs.google.com drivefrontend-pa.googleapis.com",
    "iCloud": "icloud.com icloud-content.com", "OneDrive": "onedrive.com sharepoint.com 1drv.com storage.live.com", "Dropbox": "dropbox.com dropboxapi.com dropboxusercontent.com dropboxstatic.com", "MEGA": "mega.nz mega.co.nz mega.io", "Box": "box.com boxcdn.net", "pCloud": "pcloud.com", "Backblaze": "backblaze.com backblazeb2.com", "TeraBox": "terabox.com 1024tera.com teraboxcdn.com terabox.app"},
"Work and AI": {
    "Claude": "anthropic.com claude.ai claude.com claudeusercontent.com", "ChatGPT": "openai.com chatgpt.com oaistatic.com oaiusercontent.com", "Gemini": "gemini.google.com generativelanguage.googleapis.com", "Copilot": "copilot.microsoft.com", "Perplexity": "perplexity.ai pplx.ai", "DeepSeek": "deepseek.com", "Grok": "grok.com x.ai", "Cursor": "cursor.sh cursor.com",
    "Mistral": "mistral.ai", "Hugging Face": "huggingface.co hf.co", "Ollama": "ollama.com ollama.ai", "ElevenLabs": "elevenlabs.io", "Suno / Udio": "suno.com suno.ai udio.com", "Midjourney": "midjourney.com", "Character.AI": "character.ai", "Poe": "poe.com poecdn.net", "Qwen / Kimi": "qwen.ai kimi.com moonshot.cn moonshot.ai", "Lovable / Replit / v0": "lovable.dev replit.com replit.dev v0.dev v0.app", "OpenRouter": "openrouter.ai",
    "VS Code": "vscode-cdn.net visualstudio.com exp-tas.com", "Daily (developer news)": "daily.dev",
    "GitHub": "github.com githubusercontent.com githubassets.com ghcr.io github.io githubcopilot.com", "Docker": "docker.com docker.io", "npm / Python packages": "npmjs.org npmjs.com pypi.org pythonhosted.org yarnpkg.com astral.sh nodejs.org python.org anaconda.org anaconda.com", "Other developer packages": "crates.io rust-lang.org maven.org gradle.org nuget.org golang.org go.dev packagist.org rubygems.org jsdelivr.net unpkg.com cdnjs.cloudflare.com esm.sh jsr.io deno.land bootstrapcdn.com playwright.dev",
    "GitLab / Bitbucket": "gitlab.com gitlab.io bitbucket.org", "Stack Overflow": "stackoverflow.com stackexchange.com sstatic.net askubuntu.com superuser.com serverfault.com", "JetBrains": "jetbrains.com jetbrains.space", "Developer guides": "w3schools.com geeksforgeeks.org dev.to freecodecamp.org readthedocs.io readthedocs.org tutorialspoint.com css-tricks.com hashnode.com digitalocean.com",
    "Vercel / Netlify": "vercel.com vercel.app vercel-insights.com nextjs.org netlify.com netlify.app", "Supabase / Firebase": "supabase.co supabase.com firebaseio.com firebaseapp.com firebase.google.com web.app", "Cloudflare": "cloudflare.com cloudflareinsights.com cloudflarestatus.com pages.dev workers.dev", "Amazon AWS console": "aws.amazon.com console.aws.amazon.com awsstatic.com", "Postman": "postman.com getpostman.com pstmn.io", "MCP servers and tools": "context7.com modelcontextprotocol.io smithery.ai",
    "SketchUp / Trimble": "sketchup.com trimble.com", "Autodesk": "autodesk.com autocad.com", "SAP": "sap.com hana.ondemand.com ondemand.com", "Odoo": "odoo.com", "Zoho": "zoho.com zohocdn.com zohostatic.com zoho.eu", "Google Workspace tools": "classroom.google.com forms.gle calendar.google.com calendar-pa.googleapis.com contacts.google.com keep.google.com tasks.google.com", "Translate": "translate.google.com translate.googleapis.com translate-pa.googleapis.com deepl.com reverso.net", "Grammarly": "grammarly.com grammarly.io", "Miro": "miro.com", "ClickUp / Asana / monday": "clickup.com asana.com monday.com", "Freelancing": "upwork.com fiverr.com freelancer.com mostaql.com khamsat.com", "Jobs": "wuzzuf.net indeed.com glassdoor.com bayt.com forasna.com", "Yahoo": "yahoo.com yimg.com yahoodns.net", "Proton": "proton.me protonmail.com", "Automation": "zapier.com make.com n8n.io ifttt.com",
    "Gmail": "mail.google.com gmail.com", "Microsoft 365": "office.com office365.com office.net microsoftonline.com outlook.com cloud.microsoft", "Airtable": "airtable.com airtableusercontent.com", "Notion": "notion.so notion.com",
    "Slack": "slack.com slack-edge.com", "Figma": "figma.com", "Canva": "canva.com", "Trello": "trello.com atlassian.net atlassian.com", "Adobe": "adobe.com adobe.io typekit.net"},
"Everyday apps": {
    "Google Maps": "maps.google.com maps.googleapis.com maps.gstatic.com", "Waze": "waze.com", "Uber": "uber.com", "Careem": "careem.com", "inDrive": "indrive.com indriver.com", "Talabat": "talabat.com", "elmenus": "elmenus.com", "Breadfast": "breadfast.com",
    "Vodafone": "vodafone.com.eg", "Orange": "orange.eg", "WE": "te.eg", "Etisalat (e&)": "etisalat.eg etisalat.com.eg eand.com.eg", "Fawry": "fawry.com fawrystaging.com myfawry.com", "InstaPay": "instapay.eg ipn.eg", "Egyptian banks": "cibeg.com nbe.com.eg banquemisr.com alexbank.com qnbalahli.com qnb.com.eg aaib.com bdc.com.eg hsbc.com.eg faisalbank.com.eg", "Payments": "paypal.com paypalobjects.com stripe.com stripe.network paymob.com paymobsolutions.com visa.com mastercard.com wise.com payoneer.com",
    "Egyptian government": "gov.eg", "DiDi": "didiglobal.com didi-food.com", "Swvl": "swvl.com", "Weather": "accuweather.com weather.com windy.com openweathermap.org wunderground.com", "Health and fitness": "vezeeta.com strava.com fitbit.com myfitnesspal.com garmin.com zepp.com huami.com webmd.com mayoclinic.org altibbi.com", "Property and cars": "aqarmap.com.eg propertyfinder.eg dubizzle.com.eg olx.com.eg hatla2ee.com contactcars.com", "Travel": "tripadvisor.com expedia.com agoda.com skyscanner.net skyscanner.com trip.com egyptair.com flightradar24.com fr24.com hotels.com kayak.com wego.com", "Recipes": "cookpad.com allrecipes.com", "Truecaller": "truecaller.com", "Duolingo": "duolingo.com", "Booking": "booking.com bstatic.com", "Airbnb": "airbnb.com muscache.com"},
"News and sport": {"BBC": "bbc.com bbc.co.uk bbci.co.uk bbc.net.uk", "CNN": "cnn.com cnn.io", "Al Jazeera": "aljazeera.net aljazeera.com ajplus.net", "Sky News Arabia": "skynewsarabia.com", "Al Arabiya": "alarabiya.net", "RT": "rt.com arabic.rt.com", "Reuters / AP": "reuters.com apnews.com", "New York Times": "nytimes.com nyt.com", "The Guardian": "theguardian.com guim.co.uk",
    "Youm7": "youm7.com", "Masrawy": "masrawy.com", "El Watan News": "elwatannews.com", "Al-Masry Al-Youm": "almasryalyoum.com", "Ahram": "ahram.org.eg", "Shorouk": "shorouknews.com", "Akhbar El-Yom": "akhbarelyom.com", "Cairo24": "cairo24.com", "Google News": "news.google.com", "Football and sport": "yallakora.com filgoal.com kooora.com btolat.com 365scores.com sofascore.com fotmob.com flashscore.com livescore.com espn.com goal.com onefootball.com fifa.com uefa.com premierleague.com"},
"Learning": {"Wikipedia": "wikipedia.org wikimedia.org wiktionary.org wikidata.org", "Coursera": "coursera.org", "Udemy": "udemy.com udemycdn.com udemycdn-a.com", "Khan Academy": "khanacademy.org kastatic.org", "edX": "edx.org", "Egyptian Knowledge Bank": "ekb.eg", "Moodle": "moodle.org moodlecloud.com", "Nafham": "nafham.com", "Scribd / SlideShare": "scribd.com slideshare.net", "ResearchGate / papers": "researchgate.net academia.edu sciencedirect.com springer.com jstor.org arxiv.org ncbi.nlm.nih.gov", "Quizlet / Kahoot": "quizlet.com kahoot.it kahoot.com", "Skillshare": "skillshare.com", "Goodreads / Kindle": "goodreads.com kindle.com", "WolframAlpha": "wolframalpha.com", "Brainly": "brainly.com", "TED": "ted.com tedcdn.com"},
"Security": {"McAfee": "mcafee.com", "Kaspersky": "kaspersky.com", "Avast / AVG": "avast.com avg.com avcdn.net", "ESET": "eset.com", "Norton": "norton.com symantec.com", "Bitdefender": "bitdefender.com bitdefender.net", "Malwarebytes": "malwarebytes.com mwbsys.com", "Password managers": "1password.com bitwarden.com bitwarden.net lastpass.com dashlane.com", "VirusTotal": "virustotal.com"},
"Shopping": {"Amazon": "amazon.com amazon.eg media-amazon.com ssl-images-amazon.com", "Noon": "noon.com nooncdn.com", "Jumia": "jumia.com jumia.com.eg jumia.is", "Temu": "temu.com kwcdn.com", "SHEIN": "shein.com ltwebstatic.com", "AliExpress": "aliexpress.com alicdn.com aliexpress-media.com ae01.alicdn.com", "Alibaba": "alibaba.com", "eBay": "ebay.com ebaystatic.com ebayimg.com", "Etsy": "etsy.com etsystatic.com", "IKEA": "ikea.com", "Zara": "zara.com zara.net", "H&M": "hm.com", "Shopify shops": "shopify.com myshopify.com shopifycdn.com shopifycdn.net", "B.TECH": "btech.com", "Carrefour": "carrefouregypt.com carrefour.com mafrservices.com", "2B / Raya / Dream2000": "2b.com.eg rayashop.com dream2000.com", "Sigma / El Badr": "sigma-computer.com elbadrgroupeg.store", "Trendyol": "trendyol.com dsmcdn.com", "Namshi": "namshi.com", "Decathlon": "decathlon.com.eg decathlon.com"},
"Ads and trackers": {
    "Google ads": "doubleclick.net googlesyndication.com googleadservices.com googletagservices.com google-analytics.com googletagmanager.com app-measurement.com adservice.google.com 2mdn.net",
    "Other ads and trackers": "adnxs.com criteo.com criteo.net taboola.com outbrain.com applovin.com applvn.com unity3d.com unityads.unity3d.com vungle.com inmobi.com appsflyer.com adjust.com branch.io scorecardresearch.com amazon-adsystem.com moatads.com pubmatic.com rubiconproject.com openx.net mopub.com chartboost.com supersonicads.com ironsrc.com clarity.ms hotjar.com segment.io mixpanel.com amplitude.com datadoghq.com sentry.io newrelic.com nr-data.net crashlytics.com bugsnag.com"},
"Web and other": {
    "Google": "google.com googleapis.com gstatic.com 1e100.net google.com.eg gvt2.com gvt3.com googlezip.net withgoogle.com goog", "Microsoft": "microsoft.com live.com msn.com bing.com windows.com azureedge.net msftconnecttest.com windows.net azure.com msedge.net msauth.net",
    "Apple": "apple.com aaplimg.com apple-dns.net cdn-apple.com me.com", "Firefox": "mozilla.org mozilla.com firefox.com mozilla.net", "Chrome browser": "clients2.google.com clientservices.googleapis.com update.googleapis.com chrome.google.com chromewebstore.google.com optimizationguide-pa.googleapis.com", "DuckDuckGo": "duckduckgo.com", "Yandex": "yandex.ru yandex.com yandex.net yastatic.net", "Baidu": "baidu.com bdstatic.com bcebos.com", "WordPress sites": "wordpress.com wp.com wordpress.org gravatar.com", "Wix / Squarespace sites": "wix.com wixstatic.com parastorage.com squarespace.com squarespace-cdn.com", "Blogger": "blogger.com blogspot.com", "Brave": "brave.com bravesoftware.com", "Opera": "opera.com operacdn.com opera.software",
    "System services": "digicert.com lencr.org letsencrypt.org sectigo.com globalsign.com pki.goog iana.org dns.google alidns.com ntp.org",
    "VPN": "tailscale.com tailscale.io ts.net nordvpn.com expressvpn.com protonvpn.ch protonvpn.com surfshark.com windscribe.com urban-vpn.com hotspotshield.com cloudflareclient.com", "Speed test": "speedtest.net ookla.com fast.com speed.cloudflare.com", "Hidden by the site": "cloudflare-ech.com"},
}
CATALOG["Web and other"][OTHER] = "bc.googleusercontent.com"      # rented servers, not Google's own apps
SUFFIX = {d: a for c in CATALOG.values() for a, ds in c.items() for d in ds.split()}
CATEGORY = {a: c for c, v in CATALOG.items() for a in v}
OWNERS = {"telegram": "Telegram", "facebook": "Facebook", "whatsapp": "WhatsApp", "netflix": "Netflix", "tiktok": "TikTok", "bytedance": "TikTok",
          "valve": "Steam", "apple": "Apple", "google": "Google", "anthropic": "Claude", "openai": "ChatGPT"}

GIVEN = {}                                       # site -> app, chosen on the dashboard

def learn(given):
    """Use the owner's own choices as well. They win from built-in names of the same length."""
    if given != GIVEN: GIVEN.clear(); GIVEN.update(given); app.cache_clear()

def find(name, *lists):
    p = name.split(".")
    return next((x[d] for d in (".".join(p[i:]) for i in range(len(p))) for x in lists if d in x), OTHER)

@lru_cache(50000)
def app(name):
    """App for a server name. An app name gives itself."""
    if name in CATEGORY: return name
    a = find(name, GIVEN, SUFFIX)                                       # Meta's other apps use Facebook's network too, with their own name in front:
    if a == "Facebook" and name.endswith(".fbcdn.net"): a = next((x for x in ("Instagram", "WhatsApp") if x.lower() in name.split(".")[0]), a)
    return a                                                            # instagram.fcai19-7.fna.fbcdn.net, whatsapp-cdn-shv-01-hbe1.fbcdn.net

# Countries that sell names under a second word (bbc.co.uk), and hosts where every customer has its own site.
SECOND = set("co com net org gov edu ac mil or ne go gob sch nom info biz".split())
HOSTS = set("github.io gitlab.io blogspot.com vercel.app netlify.app pages.dev workers.dev web.app firebaseapp.com herokuapp.com wordpress.com myshopify.com tumblr.com strem.fun onrender.com".split())

@lru_cache(50000)
def site(name):
    """The website a server name belongs to: news.bbc.co.uk gives bbc.co.uk."""
    p = name.split("."); two = ".".join(p[-2:])
    return ".".join(p[-3:]) if two in HOSTS or (len(p) > 2 and len(p[-1]) == 2 and p[-2] in SECOND) else two

def clean_site(name):
    """A website as typed or chosen by the owner; ValueError if it cannot be one."""
    name = name.strip().lower().strip(".")
    if not (3 < len(name) < 254 and "." in name and name.isascii() and all(c.isalnum() or c in "-." for c in name)): raise ValueError("not a website")
    return name

def owner_app(who):
    """App for the company that runs an address, for addresses without a name."""
    return next((v for k, v in OWNERS.items() if k in who.lower()), OTHER)

# Apps whose servers have addresses of their own, and companies whose addresses are shared by many of their apps
ALONE, SHARED = {"Facebook", "Instagram", "WhatsApp", "Telegram"}, {"Google", "Apple"}

def category(a): return CATEGORY.get(a, "Web and other")

# These apps send the video itself from their own servers, apart from pictures and menus.
STREAMS = {"YouTube": "googlevideo.com", "Netflix": "nflxvideo.net", "Twitch": "ttvnw.net"}

def is_media(name):
    """Whether this server sends Facebook's videos, Reels and pictures. The phone app gets all of them from the same servers, such as
    scontent.fcai19-7.fna.fbcdn.net at the internet provider; its name in the address book is xx-fbcdn-shv-01-hbe1.fbcdn.net."""
    return name.endswith(".fbcdn.net") and app(name) == "Facebook" and not {"video", "scontent", "external", "fbcdn"}.isdisjoint(name.split(".")[0].split("-"))

def is_video(name):
    """Whether a server name carries the video of a video app. Used in memory only, to estimate quality."""
    a = app(name)
    if a == STREMIO: return find(name, SUFFIX) != STREMIO                # its own servers only send menus and pictures
    return category(a) == "Video" and (a not in STREAMS or ("." + name).endswith("." + STREAMS[a]))
