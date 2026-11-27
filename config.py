import os
from dataclasses import dataclass, field

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # .env необязателен
    pass


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


@dataclass
class Config:
    # Адрес сайта с https, без косой черты в конце: https://metida.example
    site_url: str = field(default_factory=lambda: env("SITE_URL", "http://127.0.0.1:8080").rstrip("/"))
    host: str = field(default_factory=lambda: env("HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(env("PORT", "8080")))
    db_path: str = field(default_factory=lambda: env("DB_PATH", "metida.sqlite3"))

    # Почта для писем (подтверждение регистрации, уведомления). Без SMTP_HOST письма пишутся в журнал.
    smtp_host: str = field(default_factory=lambda: env("SMTP_HOST"))
    smtp_port: int = field(default_factory=lambda: int(env("SMTP_PORT", "465")))
    smtp_user: str = field(default_factory=lambda: env("SMTP_USER"))
    smtp_password: str = field(default_factory=lambda: env("SMTP_PASSWORD"))
    mail_from: str = field(default_factory=lambda: env("MAIL_FROM"))
    # Куда слать уведомления администратору: новые анкеты, непринятые экстренные заявки
    admin_email: str = field(default_factory=lambda: env("ADMIN_EMAIL"))

    # Проверка контрагентов по открытым источникам: open — живые сервисы ФНС и Федресурса,
    # demo — учебные ответы без интернета, off — выключена. Старое DADATA_TOKEN=demo тоже включает demo.
    check_mode: str = field(default_factory=lambda: (env("CHECK_MODE") or ("demo" if env("DADATA_TOKEN") == "demo" else "open")).lower())
    # 1 — раз в сутки проверять и докачивать открытые наборы ФНС старше 35 дней (большие файлы, нужен диск)
    opendata_auto: bool = field(default_factory=lambda: env("OPENDATA_AUTO", "0") == "1")
    # Ключи для push-уведомлений (создаёт установщик: python manage.py gen-vapid)
    vapid_public: str = field(default_factory=lambda: env("VAPID_PUBLIC_KEY"))
    vapid_private: str = field(default_factory=lambda: env("VAPID_PRIVATE_KEY"))
    escalate_minutes: int = field(default_factory=lambda: int(env("ESCALATE_MINUTES", "10")))
    # Политика персональных данных: пусто — сайт показывает свою страницу /privacy (оператор ниже);
    # адрес — ссылки ведут на политику, опубликованную в другом месте
    privacy_url: str = field(default_factory=lambda: env("PRIVACY_URL"))
    # Адрес сервиса «Лига-Поиск» (отдельный сервис платформы): пусто — в подвале он назван без ссылки
    search_url: str = field(default_factory=lambda: env("LIGA_SEARCH_URL"))
    # Адрес сайта программы «LIGA Harness» для ссылки в подвале: пусто — название без ссылки
    harness_url: str = field(default_factory=lambda: env("LIGA_HARNESS_URL"))
    # Оператор персональных данных и продавец (с 0.15.0). Значения по умолчанию — ИП Гапонов Д.В.
    operator_name: str = field(default_factory=lambda: env("OPERATOR_NAME", "Индивидуальный предприниматель Гапонов Денис Владимирович"))
    operator_inn: str = field(default_factory=lambda: env("OPERATOR_INN", "380803469110"))
    operator_ogrn: str = field(default_factory=lambda: env("OPERATOR_OGRNIP", "316385000079842"))
    operator_address: str = field(default_factory=lambda: env("OPERATOR_ADDRESS"))
    # Почта для обращений по персональным данным (пусто — ADMIN_EMAIL)
    privacy_email: str = field(default_factory=lambda: env("PRIVACY_EMAIL"))
    # Сроки хранения, дней: личные данные экстренных заявок, обращений к юристам, журнал писем,
    # неподтверждённые учётные записи
    sos_keep_days: int = field(default_factory=lambda: max(1, int(env("SOS_KEEP_DAYS", "180"))))
    request_keep_days: int = field(default_factory=lambda: max(30, int(env("REQUEST_KEEP_DAYS", "1095"))))
    outbox_keep_days: int = field(default_factory=lambda: max(1, int(env("OUTBOX_KEEP_DAYS", "30"))))
    unconfirmed_keep_days: int = field(default_factory=lambda: max(1, int(env("UNCONFIRMED_KEEP_DAYS", "14"))))
    environment: str = field(default_factory=lambda: env("METIDA_ENV", "development"))
    # Второй фактор обязателен для панели администратора: по умолчанию — в production
    admin_2fa: bool = field(default_factory=lambda: env("ADMIN_2FA", "1" if env("METIDA_ENV") == "production" else "0") == "1")
    demo_mode: bool = field(default_factory=lambda: env("DEMO_MODE", "0") == "1")
    trusted_proxies: str = field(default_factory=lambda: env("TRUSTED_PROXIES", "127.0.0.1,::1"))
    ai_service_key: str = field(default_factory=lambda: env('AI_SERVICE_KEY'))
    ai_service_provider: str = field(default_factory=lambda: env('AI_SERVICE_PROVIDER', 'ranvik'))
    # Файл с ключом нейросети, который задаётся в панели (пусто — ai-service.key рядом с базой)
    ai_key_file: str = field(default_factory=lambda: env('AI_KEY_FILE'))
    ai_service_model: str = field(default_factory=lambda: env('AI_SERVICE_MODEL'))
    ai_daily_limit: int = field(default_factory=lambda: max(0, int(env('AI_DAILY_LIMIT', '5'))))
    ai_global_daily_limit: int = field(default_factory=lambda: max(0, int(env('AI_GLOBAL_DAILY_LIMIT', '100'))))

    # Оплата подписки (billing.py): test — учебная касса без списания денег, yookassa — ЮKassa, пусто — выключена
    billing_provider: str = field(default_factory=lambda: env('BILLING_PROVIDER').lower())
    yookassa_shop_id: str = field(default_factory=lambda: env('YOOKASSA_SHOP_ID'))
    yookassa_secret: str = field(default_factory=lambda: env('YOOKASSA_SECRET_KEY'))
    yookassa_api: str = field(default_factory=lambda: env('YOOKASSA_API_URL', 'https://api.yookassa.ru/v3').rstrip('/'))
    # Чеки 54-ФЗ через «Чеки от ЮKassa»: 1 — передавать данные чека; ставка НДС по справочнику ЮKassa (1 — без НДС)
    yookassa_receipts: bool = field(default_factory=lambda: env('YOOKASSA_RECEIPTS', '0') == '1')
    yookassa_vat_code: int = field(default_factory=lambda: int(env('YOOKASSA_VAT_CODE', '1')))
    # 1 — чеки выбивает своя онлайн-касса, а не «Чеки от ЮKassa» (иначе production требует YOOKASSA_RECEIPTS=1)
    receipts_external: bool = field(default_factory=lambda: env('RECEIPTS_EXTERNAL', '0') == '1')
    # Цены тарифов в рублях — предварительные, Gap их ещё не утвердил
    price_month: int = field(default_factory=lambda: int(env('PRICE_MONTH', '1500')))
    price_year: int = field(default_factory=lambda: int(env('PRICE_YEAR', '15000')))
    # Документы для клиентов (с 0.11): цены по сложности при первом заполнении каталога; дальше цена правится в панели
    price_doc_simple: int = field(default_factory=lambda: int(env('PRICE_DOC_SIMPLE', '290')))
    price_doc_standard: int = field(default_factory=lambda: int(env('PRICE_DOC_STANDARD', '490')))
    price_doc_complex: int = field(default_factory=lambda: int(env('PRICE_DOC_COMPLEX', '790')))
    doc_keep_days: int = field(default_factory=lambda: max(1, int(env('DOC_KEEP_DAYS', '30'))))
    doc_seller: str = field(default_factory=lambda: env('DOC_SELLER'))  # продавец в оферте: «ИП …, ИНН …, ОГРНИП …»

    # Версии программы ЛИГА Практика (releases.py): папка для пакетов .lpu, открытый ключ подписи обновлений
    # (закрытый у разработчика, на сервер не кладётся) и ссылка на установщик для страницы /#/app
    releases_dir: str = field(default_factory=lambda: env('RELEASES_DIR', 'releases'))
    update_public_key: str = field(default_factory=lambda: env('UPDATE_PUBLIC_KEY', 'NLUME3zkbx9W64G6gRBi6lrLFTYIJNn8Tgqnejs69Uo='))
    installer_url: str = field(default_factory=lambda: env('INSTALLER_URL'))  # «ЛИГА Практика Адвокат»
    installer_url_lawyer: str = field(default_factory=lambda: env('INSTALLER_URL_LAWYER'))  # «ЛИГА Практика Юрист» (с 2.0)

    @property
    def seller(self) -> str:
        """Продавец для оферты и чеков: DOC_SELLER, а если пусто — реквизиты оператора."""
        if self.doc_seller:
            return self.doc_seller
        if self.operator_name and self.operator_inn:
            ogrn = f", ОГРНИП {self.operator_ogrn}" if self.operator_ogrn else ""
            return f"{self.operator_name}, ИНН {self.operator_inn}{ogrn}"
        return ""

    @property
    def privacy_link(self) -> str:
        return self.privacy_url or "/privacy"

    @property
    def privacy_contact(self) -> str:
        return self.privacy_email or self.admin_email

    @property
    def push_enabled(self) -> bool:
        return bool(self.vapid_public and self.vapid_private)

    @property
    def cookie_secure(self) -> bool:
        return self.site_url.startswith("https://")


config = Config()
