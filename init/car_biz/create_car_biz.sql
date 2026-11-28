-- =============================================================================
-- 汽车租赁扩展版 · PostgreSQL 建表语句（精简版，共20张表）
-- 依赖：PostgreSQL 11+
-- =============================================================================



CREATE SCHEMA IF NOT EXISTS car_biz;
SET search_path TO car_biz, public;

-- -----------------------------------------------------------------------------
-- 0. 清理
-- -----------------------------------------------------------------------------
DROP TABLE IF EXISTS payment_record CASCADE;
DROP TABLE IF EXISTS settlement_bill CASCADE;
DROP TABLE IF EXISTS insurance_record CASCADE;
DROP TABLE IF EXISTS maintenance_order CASCADE;
DROP TABLE IF EXISTS vehicle_disposal CASCADE;
DROP TABLE IF EXISTS purchase_record CASCADE;
DROP TABLE IF EXISTS sales_order CASCADE;
DROP TABLE IF EXISTS finance_repay_plan CASCADE;
DROP TABLE IF EXISTS finance_contract CASCADE;
DROP TABLE IF EXISTS finance_product CASCADE;
DROP TABLE IF EXISTS rent_order CASCADE;
DROP TABLE IF EXISTS customer_info CASCADE;
DROP TABLE IF EXISTS vehicle_stock CASCADE;
DROP TABLE IF EXISTS car_info CASCADE;
DROP TABLE IF EXISTS service_staff CASCADE;
DROP TABLE IF EXISTS branch_info CASCADE;
DROP TABLE IF EXISTS supplier CASCADE;
DROP TABLE IF EXISTS address_info CASCADE;
DROP TABLE IF EXISTS city_info CASCADE;
DROP TABLE IF EXISTS country_info CASCADE;

-- 兼容旧命名清理
DROP TABLE IF EXISTS rent_bill CASCADE;
DROP TABLE IF EXISTS car_inventory CASCADE;
DROP TABLE IF EXISTS car_type_rel CASCADE;
DROP TABLE IF EXISTS car_supplier_rel CASCADE;
DROP TABLE IF EXISTS car_type CASCADE;
DROP TABLE IF EXISTS remark_lang CASCADE;

DROP FUNCTION IF EXISTS set_update_time() CASCADE;


-- -----------------------------------------------------------------------------
-- 1. 基础维表
-- -----------------------------------------------------------------------------

CREATE TABLE country_info (
    country_id   serial       NOT NULL,
    country      varchar(50)  NOT NULL,
    update_time  timestamp    NOT NULL DEFAULT now(),
    CONSTRAINT pk_country_info PRIMARY KEY (country_id)
);
COMMENT ON TABLE country_info IS '国家/地区维度';


CREATE TABLE city_info (
    city_id      serial       NOT NULL,
    city         varchar(50)  NOT NULL,
    country_id   integer      NOT NULL,
    update_time  timestamp    NOT NULL DEFAULT now(),
    CONSTRAINT pk_city_info PRIMARY KEY (city_id)
);
COMMENT ON TABLE city_info IS '城市维度，归属于国家';


CREATE TABLE address_info (
    address_id    serial       NOT NULL,
    address       varchar(50)  NOT NULL,
    address2      varchar(50)  DEFAULT NULL,
    district      varchar(20)  NOT NULL,
    city_id       integer      NOT NULL,
    postal_code   varchar(10)  DEFAULT NULL,
    phone         varchar(20)  NOT NULL,
    update_time   timestamp    NOT NULL DEFAULT now(),
    CONSTRAINT pk_address_info PRIMARY KEY (address_id)
);
COMMENT ON TABLE address_info IS '地址信息';
COMMENT ON COLUMN address_info.district IS '行政区/商圈';


CREATE TABLE supplier (
    supplier_id    serial       NOT NULL,
    supplier_name  varchar(45)  NOT NULL,
    contact_name   varchar(45)  NOT NULL,
    supplier_type  varchar(20)  NOT NULL DEFAULT '车源方',
    update_time    timestamp    NOT NULL DEFAULT now(),
    CONSTRAINT pk_supplier PRIMARY KEY (supplier_id),
    CONSTRAINT chk_supplier_type CHECK (
        supplier_type IN ('车源方','维修厂','保险公司','拍卖商','物流商','其他')
    )
);
COMMENT ON TABLE supplier IS '供应商/服务商主数据';
COMMENT ON COLUMN supplier.supplier_type IS '车源方、维修厂、保险公司、拍卖商等';


CREATE TABLE branch_info (
    branch_id          serial    NOT NULL,
    manager_staff_id   integer   NOT NULL,
    address_id         integer   NOT NULL,
    branch_type        varchar(20) NOT NULL DEFAULT '综合',
    update_time        timestamp NOT NULL DEFAULT now(),
    CONSTRAINT pk_branch_info PRIMARY KEY (branch_id),
    CONSTRAINT chk_branch_type CHECK (
        branch_type IN ('租赁','销售','综合','维修')
    )
);
COMMENT ON TABLE branch_info IS '租车/销售/综合/维修门店';
COMMENT ON COLUMN branch_info.branch_type IS '门店类型：租赁、销售、综合、维修';


CREATE TABLE service_staff (
    staff_id      serial       NOT NULL,
    first_name    varchar(45)  NOT NULL,
    last_name     varchar(45)  NOT NULL,
    address_id    integer      NOT NULL,
    email         varchar(50)  DEFAULT NULL,
    branch_id     integer      NOT NULL,
    is_active     boolean      NOT NULL DEFAULT true,
    job_type      varchar(20)  NOT NULL DEFAULT '租赁顾问',
    update_time   timestamp    NOT NULL DEFAULT now(),
    CONSTRAINT pk_service_staff PRIMARY KEY (staff_id),
    CONSTRAINT chk_job_type CHECK (
        job_type IN ('租赁顾问','销售顾问','维修接待','财务','店长','其他')
    )
);
COMMENT ON TABLE service_staff IS '门店服务人员主数据';
COMMENT ON COLUMN service_staff.job_type IS '岗位类型：租赁顾问、销售顾问、维修接待、财务、店长等';


-- -----------------------------------------------------------------------------
-- 2. 车辆与库存
-- -----------------------------------------------------------------------------

CREATE TABLE car_info (
    car_id             serial        NOT NULL,
    car_vin            varchar(64)   NOT NULL,
    brand              varchar(50)   NOT NULL,
    series             varchar(50)   NOT NULL,
    model              varchar(80)   NOT NULL,
    model_year         integer       DEFAULT NULL,
    config             varchar(200)  DEFAULT NULL,
    color              varchar(30)   DEFAULT NULL,
    energy_type        varchar(20)   DEFAULT NULL,
    seat_count         smallint      DEFAULT NULL,
    guide_price        numeric(12,2) DEFAULT NULL,
    car_desc           text          DEFAULT NULL,
    manufacture_year   integer       DEFAULT NULL,
    max_rent_days      integer       NOT NULL DEFAULT 3,
    day_rent_price     numeric(10,2) NOT NULL DEFAULT 4.99,
    mileage            integer       DEFAULT NULL,
    car_value          numeric(12,2) NOT NULL DEFAULT 19.99,
    car_grade          varchar(10)   NOT NULL DEFAULT '经济型',
    supplier_id        integer       DEFAULT NULL,
    ownership_type     varchar(20)   NOT NULL DEFAULT '自有',
    is_rentable        boolean       NOT NULL DEFAULT true,
    is_sellable        boolean       NOT NULL DEFAULT true,
    extra_option       text[]        DEFAULT NULL,
    update_time        timestamp     NOT NULL DEFAULT now(),
    CONSTRAINT pk_car_info PRIMARY KEY (car_id),
    CONSTRAINT uq_car_info_vin UNIQUE (car_vin),
    CONSTRAINT chk_energy_type CHECK (
        energy_type IN ('汽油','柴油','纯电','插电混动','油电混动')
    ),
    CONSTRAINT chk_car_grade CHECK (
        car_grade IN ('经济型','舒适型','商务型','SUV','豪华型')
    ),
    CONSTRAINT chk_max_rent_days CHECK (max_rent_days >= 0),
    CONSTRAINT chk_day_rent_price CHECK (day_rent_price >= 0),
    CONSTRAINT chk_car_value CHECK (car_value >= 0)
);
COMMENT ON TABLE car_info IS '车辆档案与商品信息：VIN、品牌车系车型配置、租金、估值、可租可售标志';
COMMENT ON COLUMN car_info.car_vin            IS '车架号VIN，全局唯一，车辆业务主键';
COMMENT ON COLUMN car_info.brand              IS '品牌';
COMMENT ON COLUMN car_info.series             IS '车系';
COMMENT ON COLUMN car_info.model              IS '车型/配置名称，如朗逸2023款1.5L自动满逸版';
COMMENT ON COLUMN car_info.model_year         IS '车型年款';
COMMENT ON COLUMN car_info.config             IS '车辆配置摘要，如变速箱、驱动形式、天窗、座椅材质等';
COMMENT ON COLUMN car_info.guide_price        IS '厂家指导价/新车指导价（元）';
COMMENT ON COLUMN car_info.manufacture_year   IS '车辆实际出厂年份';
COMMENT ON COLUMN car_info.max_rent_days      IS '单次最长租期（天），0表示不限制或按业务另行约定';
COMMENT ON COLUMN car_info.day_rent_price     IS '当前单日租金（元/天）';
COMMENT ON COLUMN car_info.mileage            IS '当前表显里程（km）';
COMMENT ON COLUMN car_info.car_value          IS '车辆当前估值（元）';
COMMENT ON COLUMN car_info.is_rentable IS
'车辆是否允许进入租赁业务。判断“当前可租”必须结合vehicle_stock.is_rent_listed和stock_status，本字段不能单独使用';
COMMENT ON COLUMN car_info.is_sellable IS
'车辆是否允许进入销售/处置业务。判断“当前可售”必须结合vehicle_stock.is_sale_listed和stock_status，本字段不能单独使用';


CREATE TABLE vehicle_stock (
    stock_id                serial        NOT NULL,
    car_id                  integer       NOT NULL,
    branch_id               integer       NOT NULL,
    stock_status            varchar(10)   NOT NULL DEFAULT '可用',
    is_rent_listed          boolean       NOT NULL DEFAULT false,
    is_sale_listed          boolean       NOT NULL DEFAULT false,
    lock_biz_type           varchar(20)   DEFAULT NULL,
    lock_biz_id             integer       DEFAULT NULL,
    sale_list_price         numeric(12,2) DEFAULT NULL,
    rent_day_price_snapshot numeric(10,2) DEFAULT NULL,
    stock_in_time           timestamp     NOT NULL DEFAULT now(),
    list_time               timestamp     DEFAULT NULL,
    is_valid                boolean       NOT NULL DEFAULT true,
    update_time             timestamp     NOT NULL DEFAULT now(),
    CONSTRAINT pk_vehicle_stock PRIMARY KEY (stock_id),
    CONSTRAINT chk_stock_status CHECK (
        stock_status IN ('可用','锁定','已租','已售','维修中','处置中')
    ),
    CONSTRAINT chk_stock_sold_not_listed CHECK (
        stock_status <> '已售' OR (is_rent_listed = false AND is_sale_listed = false)
    ),
    CONSTRAINT chk_stock_status_listed CHECK (
        stock_status NOT IN ('维修中','处置中') OR (is_rent_listed = false AND is_sale_listed = false)
    )
);
COMMENT ON TABLE vehicle_stock IS '统一车辆库存：一辆车同一时刻仅一条有效库存';
COMMENT ON COLUMN vehicle_stock.stock_status IS '物理状态：可用、锁定、已租、已售、维修中、处置中；单值互斥';
COMMENT ON COLUMN vehicle_stock.is_rent_listed IS '当前门店是否上架到租赁池';
COMMENT ON COLUMN vehicle_stock.is_sale_listed IS '当前门店是否上架到销售池';
COMMENT ON COLUMN vehicle_stock.lock_biz_type IS '锁定业务类型：租赁订单、销售订单、融资合同、维修工单、处置单等';
COMMENT ON COLUMN vehicle_stock.lock_biz_id IS '锁定业务单号，与lock_biz_type配合';
COMMENT ON COLUMN vehicle_stock.sale_list_price IS '当前销售挂牌价；未上架销售时可为空';
COMMENT ON COLUMN vehicle_stock.rent_day_price_snapshot IS '当前上架租赁的日租金快照；未上架租赁时可为空';


-- -----------------------------------------------------------------------------
-- 3. 客户与租赁
-- -----------------------------------------------------------------------------

CREATE TABLE customer_info (
    customer_id       serial       NOT NULL,
    customer_type     varchar(10)  NOT NULL DEFAULT '个人',
    first_name        varchar(45)  DEFAULT NULL,
    last_name         varchar(45)  DEFAULT NULL,
    company_name      varchar(100) DEFAULT NULL,
    id_type           varchar(20)  DEFAULT NULL,
    id_no             varchar(50)  DEFAULT NULL,
    email             varchar(50)  DEFAULT NULL,
    address_id        integer      NOT NULL,
    reg_branch_id     integer      NOT NULL,
    is_account_valid  boolean      NOT NULL DEFAULT true,
    register_time     date         NOT NULL DEFAULT current_date,
    customer_level    varchar(20)  DEFAULT NULL,
    source_channel    varchar(50)  DEFAULT NULL,
    active_tag        integer      DEFAULT NULL,
    update_time       timestamp    NOT NULL DEFAULT now(),
    CONSTRAINT pk_customer_info PRIMARY KEY (customer_id),
    CONSTRAINT chk_customer_type CHECK (customer_type IN ('个人','企业'))
);
COMMENT ON TABLE customer_info IS '统一客户主数据';
COMMENT ON COLUMN customer_info.customer_type IS '客户类型：个人、企业';
COMMENT ON COLUMN customer_info.company_name IS '企业名称；个人客户为空';
COMMENT ON COLUMN customer_info.id_type IS '证件类型：身份证、护照、统一社会信用代码等';
COMMENT ON COLUMN customer_info.source_channel IS '客户来源渠道：门店、线上、渠道合作等';
COMMENT ON COLUMN customer_info.active_tag IS '活跃标记：1=活跃，0=沉睡';


CREATE TABLE rent_order (
    order_id             serial       NOT NULL,
    rent_start_time      timestamp    NOT NULL,
    stock_id             integer      NOT NULL,
    customer_id            integer      NOT NULL,
    rent_end_time        timestamp    DEFAULT NULL,
    service_staff_id     integer      NOT NULL,
    pickup_branch_id     integer      DEFAULT NULL,
    return_branch_id     integer      DEFAULT NULL,
    order_status         varchar(10)  NOT NULL DEFAULT '预订',
    rent_type            varchar(20)  NOT NULL DEFAULT '短租',
    rent_day_price_snapshot numeric(10,2) DEFAULT NULL,
    deposit_amount       numeric(12,2) NOT NULL DEFAULT 0,
    contract_no          varchar(50)  DEFAULT NULL,
    update_time          timestamp    NOT NULL DEFAULT now(),
    CONSTRAINT pk_rent_order PRIMARY KEY (order_id),
    CONSTRAINT uq_rent_order_stock_start UNIQUE (stock_id, rent_start_time),
    CONSTRAINT chk_rent_order_status CHECK (
        order_status IN ('预订','在租','已还车','已取消','异常')
    )
);
COMMENT ON TABLE rent_order IS '租赁订单事实表：一条记录对应一次租赁订单，记录客户、车辆库存、取车/还车时间、取还车门店、经办店员、租金快照与押金。';
COMMENT ON COLUMN rent_order.rent_end_time IS '还车时间；NULL表示车辆尚未归还';
COMMENT ON COLUMN rent_order.pickup_branch_id IS '取车门店ID，为空时可默认取vehicle_stock.branch_id';
COMMENT ON COLUMN rent_order.return_branch_id IS '还车门店ID，支持异地还车，未还车时可为空';
COMMENT ON COLUMN rent_order.order_status IS '订单状态：预订、在租、已还车、已取消、异常；用于区分订单生命周期';
COMMENT ON COLUMN rent_order.rent_type IS '租赁类型：短租、长租等';
COMMENT ON COLUMN rent_order.rent_day_price_snapshot IS '下单时锁定的日租金快照（元/天）';
COMMENT ON COLUMN rent_order.deposit_amount IS '租赁押金金额（元）；用于押金收取与退还分析，不等同于租金收入';
COMMENT ON COLUMN rent_order.contract_no IS '租赁合同编号';


-- -----------------------------------------------------------------------------
-- 4. 融资租赁
-- -----------------------------------------------------------------------------

CREATE TABLE finance_product (
    product_id             serial        NOT NULL,
    product_name           varchar(100)  NOT NULL,
    down_payment_ratio     numeric(5,2)  NOT NULL DEFAULT 0,
    term_months            integer       NOT NULL,
    interest_rate          numeric(6,4)  NOT NULL DEFAULT 0,
    balloon_ratio          numeric(5,2)  NOT NULL DEFAULT 0,
    applicable_car_grade   varchar(50)   DEFAULT NULL,
    status                 varchar(10)   NOT NULL DEFAULT '启用',
    update_time            timestamp     NOT NULL DEFAULT now(),
    CONSTRAINT pk_finance_product PRIMARY KEY (product_id),
    CONSTRAINT chk_finance_product_status CHECK (status IN ('启用','停用')),
    CONSTRAINT chk_finance_term CHECK (term_months > 0),
    CONSTRAINT chk_down_payment_ratio CHECK (down_payment_ratio BETWEEN 0 AND 100),
    CONSTRAINT chk_balloon_ratio      CHECK (balloon_ratio BETWEEN 0 AND 100),
    CONSTRAINT chk_interest_rate      CHECK (interest_rate >= 0)
);
COMMENT ON TABLE finance_product IS '融资租赁/以租代购产品维表：定义首付比例、期限、利率、尾款比例等产品参数。';
COMMENT ON COLUMN finance_product.down_payment_ratio IS '首付比例，单位百分比，如20.00表示首付20%';
COMMENT ON COLUMN finance_product.term_months IS '融资期限，单位月';
COMMENT ON COLUMN finance_product.interest_rate IS '年化利率，单位百分比，如5.2500表示年化5.25%；0表示无息或贴息产品';
COMMENT ON COLUMN finance_product.balloon_ratio IS '尾款比例，单位百分比，如30.00表示到期需支付车价30%的尾款；0表示无尾款，适用于等额本息类产品';
COMMENT ON COLUMN finance_product.applicable_car_grade IS '适用车辆等级；多个等级可用逗号分隔；NULL表示不限车型等级';
COMMENT ON COLUMN finance_product.status IS '产品状态：启用、停用；停用后不允许新签合同，但已签合同继续执行';



CREATE TABLE finance_contract (
    finance_contract_id   serial        NOT NULL,
    contract_no           varchar(50)   NOT NULL,
    customer_id             integer       NOT NULL,
    car_id                integer       NOT NULL,
    product_id            integer       NOT NULL,
    down_payment_amount   numeric(12,2) NOT NULL DEFAULT 0,
    finance_amount        numeric(12,2) NOT NULL,
    term_months           integer       NOT NULL,
    interest_rate         numeric(6,4)  NOT NULL DEFAULT 0,
    balloon_ratio         numeric(5,2)  NOT NULL DEFAULT 0,
    start_date            date          NOT NULL,
    end_date              date          DEFAULT NULL,
    contract_status       varchar(10)   NOT NULL DEFAULT '生效',
    settle_date           date          DEFAULT NULL,
    ownership_transfer_date date        DEFAULT NULL,
    update_time           timestamp     NOT NULL DEFAULT now(),
    CONSTRAINT pk_finance_contract PRIMARY KEY (finance_contract_id),
    CONSTRAINT uq_finance_contract_no UNIQUE (contract_no),
    CONSTRAINT chk_finance_contract_status CHECK (
        contract_status IN ('生效','结清','逾期','终止')
    ),
    CONSTRAINT chk_finance_amount CHECK (finance_amount >= 0),
    CONSTRAINT chk_down_payment_amount CHECK (down_payment_amount >= 0),
    CONSTRAINT chk_finance_contract_term CHECK (term_months > 0),
    CONSTRAINT chk_finance_interest_rate CHECK (interest_rate >= 0),
    CONSTRAINT chk_finance_balloon_ratio CHECK (balloon_ratio BETWEEN 0 AND 100)
);
COMMENT ON TABLE finance_contract IS  '融资租赁合同事实表：一条记录对应一份融资租赁/以租代购合同，记录客户融资租赁时首付、融资额、期限、结清、所有权转移等。';
COMMENT ON COLUMN finance_contract.contract_status IS '合同状态：生效=正常履约中；结清=全部应还款已还清；逾期=存在逾期未还款；终止=提前终止、违约终止或车辆收回';
COMMENT ON COLUMN finance_contract.down_payment_amount IS '首付金额（元）';
COMMENT ON COLUMN finance_contract.finance_amount IS '融资额（元），即客户需要分期偿还的本金部分；以合同签订时确定的金额为准，不含利息';
COMMENT ON COLUMN finance_contract.term_months IS '融资期限（月），本合同的还款期数';
COMMENT ON COLUMN finance_contract.interest_rate IS '年化利率，单位百分比，0表示无息或贴息合同';
COMMENT ON COLUMN finance_contract.balloon_ratio IS '尾款比例，单位百分比；0表示无尾款';
COMMENT ON COLUMN finance_contract.start_date IS '合同起租日/生效日，融资租赁还款计划的起算日期；与finance_repay_plan.due_date配合使用';
COMMENT ON COLUMN finance_contract.end_date IS '合同到期日；NULL表示未约定固定到期日或尚未计算';
COMMENT ON COLUMN finance_contract.settle_date IS '结清日期，合同全部应还款实际还清的日期；可能早于end_date（提前结清）或等于end_date；未结清时为NULL';
COMMENT ON COLUMN finance_contract.ownership_transfer_date IS '所有权转移日期，合同结清/到期后车辆过户给客户的日期；未转移时为NULL';

CREATE TABLE finance_repay_plan (
    plan_id               serial        NOT NULL,
    finance_contract_id   integer       NOT NULL,
    period_no             integer       NOT NULL,
    due_date              date          NOT NULL,
    principal_amount      numeric(12,2) NOT NULL DEFAULT 0,
    interest_amount       numeric(12,2) NOT NULL DEFAULT 0,
    total_amount          numeric(12,2) NOT NULL,
    paid_amount           numeric(12,2) NOT NULL DEFAULT 0,
    status                varchar(10)   NOT NULL DEFAULT '未还',
    update_time           timestamp     NOT NULL DEFAULT now(),
    CONSTRAINT pk_finance_repay_plan PRIMARY KEY (plan_id),
    CONSTRAINT uq_finance_repay_plan UNIQUE (finance_contract_id, period_no),
    CONSTRAINT chk_repay_status CHECK (
        status IN ('未还','部分已还','已还','逾期')
    ),
    CONSTRAINT chk_repay_amount CHECK (
        total_amount = principal_amount + interest_amount
        AND paid_amount >= 0
        AND paid_amount <= total_amount
    )
);

COMMENT ON TABLE finance_repay_plan IS '融资租赁还款计划表：一份合同按期限拆成多期，一行对应一期应还款';
COMMENT ON COLUMN finance_repay_plan.plan_id IS '还款计划行ID';
COMMENT ON COLUMN finance_repay_plan.period_no IS '期次号，从1开始递增';
COMMENT ON COLUMN finance_repay_plan.due_date IS '本期应还日期';
COMMENT ON COLUMN finance_repay_plan.total_amount IS '本期应还总额（元）';
COMMENT ON COLUMN finance_repay_plan.paid_amount IS '本期已还金额（元）';
COMMENT ON COLUMN finance_repay_plan.status IS '还款状态：未还/部分已还/已还/逾期';


-- -----------------------------------------------------------------------------
-- 5. 销售、采购与处置
-- -----------------------------------------------------------------------------

CREATE TABLE sales_order (
    sales_order_id     serial        NOT NULL,
    order_no           varchar(50)   NOT NULL,
    customer_id          integer       NOT NULL,
    car_id             integer       NOT NULL,
    sales_branch_id    integer       NOT NULL,
    sales_staff_id     integer       DEFAULT NULL,
    channel_name       varchar(50)   DEFAULT NULL,
    channel_type       varchar(20)   DEFAULT NULL,
    order_status       varchar(10)   NOT NULL DEFAULT '已订',
    deal_price         numeric(12,2) NOT NULL,
    discount_amount    numeric(12,2) NOT NULL DEFAULT 0,
    deposit_amount     numeric(12,2) NOT NULL DEFAULT 0,
    delivery_time      timestamp     DEFAULT NULL,
    delivery_mileage   integer       DEFAULT NULL,
    transfer_time      timestamp     DEFAULT NULL,
    license_plate      varchar(20)   DEFAULT NULL,
    commission_amount  numeric(12,2) NOT NULL DEFAULT 0,
    commission_status  varchar(20)   NOT NULL DEFAULT '待结算',
    contract_no        varchar(50)   DEFAULT NULL,
    update_time        timestamp     NOT NULL DEFAULT now(),
    CONSTRAINT pk_sales_order PRIMARY KEY (sales_order_id),
    CONSTRAINT uq_sales_order_no UNIQUE (order_no),
    CONSTRAINT chk_sales_order_status CHECK (
        order_status IN ('已订','已交付','已过户','已取消')
    )
);
COMMENT ON TABLE sales_order IS '销售订单：一条记录对应一笔车辆销售，整合下单、交付、过户阶段，保留销售渠道与佣金信息';
COMMENT ON COLUMN sales_order.sales_branch_id IS '销售门店ID';
COMMENT ON COLUMN sales_order.sales_staff_id IS '销售顾问ID';
COMMENT ON COLUMN sales_order.channel_name IS '销售渠道名称，如门店直销、电商平台、车商合作等';
COMMENT ON COLUMN sales_order.channel_type IS '渠道类型：直销、线上、渠道合作、车商等';
COMMENT ON COLUMN sales_order.order_status IS '订单状态：已订、已交付、已过户、已取消';
COMMENT ON COLUMN sales_order.deal_price IS '成交价（元），车辆实际销售价格';
COMMENT ON COLUMN sales_order.discount_amount IS '优惠金额（元），成交价之外的让利总额';
COMMENT ON COLUMN sales_order.deposit_amount IS '定金金额（元）';
COMMENT ON COLUMN sales_order.delivery_time IS '交付时间；未交付时为空';
COMMENT ON COLUMN sales_order.delivery_mileage IS '交付时车辆里程（km）';
COMMENT ON COLUMN sales_order.transfer_time IS '过户时间；未过户时为空，过户完成是销售终态';
COMMENT ON COLUMN sales_order.license_plate IS '上牌车牌号；未上牌时为空';
COMMENT ON COLUMN sales_order.commission_amount IS '渠道佣金金额（元），应支付给销售渠道的费用；无渠道或直销为0';
COMMENT ON COLUMN sales_order.commission_status IS '佣金结算状态：待结算、已结算、无需结算等';


CREATE TABLE purchase_record (
    purchase_id          serial        NOT NULL,
    purchase_no          varchar(50)   NOT NULL,
    car_id               integer       NOT NULL,
    supplier_id          integer       NOT NULL,
    purchase_branch_id   integer       DEFAULT NULL,
    purchase_location    varchar(100)  DEFAULT NULL,
    purchase_time        timestamp     NOT NULL DEFAULT now(),
    purchase_cost        numeric(12,2) NOT NULL,
    status               varchar(10)   NOT NULL DEFAULT '已下单',
    update_time          timestamp     NOT NULL DEFAULT now(),
    CONSTRAINT pk_purchase_record PRIMARY KEY (purchase_id),
    CONSTRAINT uq_purchase_record_no UNIQUE (purchase_no),
    CONSTRAINT uq_purchase_record_car UNIQUE (car_id),
    CONSTRAINT chk_purchase_status CHECK (
        status IN ('已下单','已入库','已取消')
    )
);
COMMENT ON TABLE purchase_record IS '采购记录：一车一条，记录采购时间、成本、门店、地点';


CREATE TABLE vehicle_disposal (
    disposal_id       serial        NOT NULL,
    car_id            integer       NOT NULL,
    disposal_method   varchar(10)   NOT NULL,
    appraiser         varchar(45)   DEFAULT NULL,
    appraisal_time    timestamp     DEFAULT NULL,
    appraisal_price   numeric(12,2) DEFAULT NULL,
    condition_grade   varchar(20)   DEFAULT NULL,
    list_price        numeric(12,2) DEFAULT NULL,
    deal_price        numeric(12,2) DEFAULT NULL,
    buyer_name        varchar(100)  DEFAULT NULL,
    disposal_time     timestamp     DEFAULT NULL,
    status            varchar(10)   NOT NULL DEFAULT '待处置',
    sales_order_id    integer       DEFAULT NULL,
    update_time       timestamp     NOT NULL DEFAULT now(),
    CONSTRAINT pk_vehicle_disposal PRIMARY KEY (disposal_id),
    CONSTRAINT chk_disposal_method CHECK (
        disposal_method IN ('零售','拍卖','批发','报废')
    ),
    CONSTRAINT chk_disposal_status CHECK (
        status IN ('待处置','处置中','已完成','已取消')
    ),
    CONSTRAINT chk_condition_grade CHECK (
        condition_grade IN ('准新车','优','良','一般','事故','待报废')
    )
);
COMMENT ON TABLE vehicle_disposal IS '车辆处置表：一条记录对应一辆退役/淘汰车辆的评估与处置过程';

COMMENT ON COLUMN vehicle_disposal.disposal_method IS '处置方式';
COMMENT ON COLUMN vehicle_disposal.appraiser IS '评估师姓名；记录车况评估责任人';
COMMENT ON COLUMN vehicle_disposal.appraisal_time IS '评估时间';
COMMENT ON COLUMN vehicle_disposal.appraisal_price IS '评估价（元）';
COMMENT ON COLUMN vehicle_disposal.condition_grade IS '车况等级：准新车、优、良、一般、事故、待报废；为空表示尚未评估';
COMMENT ON COLUMN vehicle_disposal.list_price IS '挂牌价（元），处置上架或拍卖起拍价格；未挂牌时为空';
COMMENT ON COLUMN vehicle_disposal.deal_price IS '成交价（元），实际处置成交金额';
COMMENT ON COLUMN vehicle_disposal.buyer_name IS '买方名称，个人姓名或车商/回收企业名称；报废方式下为回收企业';
COMMENT ON COLUMN vehicle_disposal.disposal_time IS '处置成交时间；未成交时为空';
COMMENT ON COLUMN vehicle_disposal.status IS '处置状态';
COMMENT ON COLUMN vehicle_disposal.sales_order_id IS '关联销售订单ID';



-- -----------------------------------------------------------------------------
-- 6. 维修与保险
-- -----------------------------------------------------------------------------

CREATE TABLE maintenance_order (
    maintenance_id    serial        NOT NULL,
    car_id            integer       NOT NULL,
    supplier_id       integer       DEFAULT NULL,
    branch_id         integer       DEFAULT NULL,
    order_type        varchar(10)   NOT NULL,
    in_time           timestamp     NOT NULL,
    out_time          timestamp     DEFAULT NULL,
    mileage           integer       DEFAULT NULL,
    total_cost        numeric(12,2) NOT NULL DEFAULT 0,
    rent_order_id     integer       DEFAULT NULL,
    status            varchar(10)   NOT NULL DEFAULT '待维修',
    update_time       timestamp     NOT NULL DEFAULT now(),
    CONSTRAINT pk_maintenance_order PRIMARY KEY (maintenance_id),
    CONSTRAINT chk_maintenance_type CHECK (
        order_type IN ('保养','维修','事故')
    ),
    CONSTRAINT chk_maintenance_status CHECK (
        status IN ('待维修','维修中','已完成','已取消')
    )
);
COMMENT ON TABLE maintenance_order IS '维修保养工单主表：记录车辆维修保养的进出厂时间、工单类型、里程、总费用及关联租赁订单，仅租赁场景，其他场景不涉及维修保养';
COMMENT ON COLUMN maintenance_order.rent_order_id IS '关联租赁订单ID';


CREATE TABLE insurance_record (
    record_id              serial        NOT NULL,
    car_id                 integer       NOT NULL,
    insurer_supplier_id    integer       DEFAULT NULL,
    policy_no              varchar(50)   DEFAULT NULL,
    insurance_type         varchar(50)   DEFAULT NULL,
    start_date             date          DEFAULT NULL,
    end_date               date          DEFAULT NULL,
    insured_amount         numeric(12,2) DEFAULT NULL,
    premium                numeric(12,2) DEFAULT NULL,
    accident_time          timestamp     DEFAULT NULL,
    report_no              varchar(50)   DEFAULT NULL,
    assessed_loss          numeric(12,2) DEFAULT NULL,
    claim_amount           numeric(12,2) DEFAULT NULL,
    liability_party        varchar(50)   DEFAULT NULL,
    maintenance_order_id   integer       DEFAULT NULL,
    status                 varchar(10)   NOT NULL DEFAULT '有效',
    update_time            timestamp     NOT NULL DEFAULT now(),
    CONSTRAINT pk_insurance_record PRIMARY KEY (record_id),
    CONSTRAINT chk_insurance_status CHECK (
        status IN ('有效','理赔中','已结案','失效')
    )
);
COMMENT ON TABLE insurance_record IS '保险与理赔记录表：一条记录对应一张保单或一次理赔事件，车辆投保、保费、事故、定损、理赔与责任归属；同一车辆可能有多条记录（多张保单、多次理赔）';
COMMENT ON COLUMN insurance_record.insurer_supplier_id IS '保险公司ID';
COMMENT ON COLUMN insurance_record.policy_no IS '保单号，保险公司出具的保单唯一编号';
COMMENT ON COLUMN insurance_record.insurance_type IS '险种，如交强险、车损险、第三者责任险、座位险等';
COMMENT ON COLUMN insurance_record.start_date IS '保险起保日期';
COMMENT ON COLUMN insurance_record.status IS '记录状态：有效=保单生效中且无理赔；理赔中=已报案正在理赔；已结案=理赔完成；失效=保单过期或已退保';
COMMENT ON COLUMN insurance_record.end_date IS '保险终保日期';
COMMENT ON COLUMN insurance_record.insured_amount IS '保额（元），保险公司承担的最高赔偿限额';
COMMENT ON COLUMN insurance_record.premium IS '保费（元），公司为该保单支付的保险费用';
COMMENT ON COLUMN insurance_record.accident_time IS '事故发生时间；为空表示该记录仅为投保记录，尚无理赔事件';
COMMENT ON COLUMN insurance_record.report_no IS '报案号，保险公司受理理赔时生成的编号';
COMMENT ON COLUMN insurance_record.assessed_loss IS '定损金额（元），保险公司或评估方核定的损失金额';
COMMENT ON COLUMN insurance_record.claim_amount IS '实际理赔金额（元），保险公司最终赔付的金额';
COMMENT ON COLUMN insurance_record.liability_party IS '责任方，如租客全责、对方全责、双方同责、自然灾害等；用于事故责任分析和追偿判断';
COMMENT ON COLUMN insurance_record.maintenance_order_id IS '维修工单ID';


-- -----------------------------------------------------------------------------
-- 7. 统一结算与收付款
-- -----------------------------------------------------------------------------

CREATE TABLE settlement_bill (
    bill_id          serial        NOT NULL,
    bill_no          varchar(50)   NOT NULL,
    settle_direction varchar(10)   NOT NULL,
    party_type       varchar(10)   NOT NULL,
    customer_id      integer       DEFAULT NULL,
    supplier_id      integer       DEFAULT NULL,
    biz_type         varchar(20)   NOT NULL,
    biz_id           integer       DEFAULT NULL,
    due_amount       numeric(12,2) NOT NULL DEFAULT 0,
    paid_amount      numeric(12,2) NOT NULL DEFAULT 0,
    unpaid_amount    numeric(12,2) NOT NULL DEFAULT 0,
    due_date         date          DEFAULT NULL,
    status           varchar(10)   NOT NULL DEFAULT '未结',
    update_time      timestamp     NOT NULL DEFAULT now(),
    CONSTRAINT pk_settlement_bill PRIMARY KEY (bill_id),
    CONSTRAINT uq_settlement_bill_no UNIQUE (bill_no),
    CONSTRAINT chk_settle_direction CHECK (settle_direction IN ('应收','应付')),
    CONSTRAINT chk_party_type CHECK (party_type IN ('客户','供应商')),
    CONSTRAINT chk_settlement_party CHECK (
        (party_type = '客户' AND customer_id IS NOT NULL AND supplier_id IS NULL)
        OR
        (party_type = '供应商' AND supplier_id IS NOT NULL AND customer_id IS NULL)
    ),
    CONSTRAINT chk_settlement_biz CHECK (
        biz_type IN (
            '租赁租金','租赁押金','租赁押金退还','租赁违约金',
            '销售车款','融资首付','融资还款',
            '维修费','采购款','渠道佣金','保险保费','保险理赔','处置款'
        )
    ),
    CONSTRAINT chk_settlement_status CHECK (
        status IN ('未结','部分结清','已结清','逾期','取消')
    ),
    CONSTRAINT chk_settlement_amount CHECK (
        due_amount >= 0
        AND paid_amount >= 0
        AND paid_amount <= due_amount
        AND unpaid_amount = due_amount - paid_amount
    )
);

-- 一期融资还款计划只对应一张结算单
CREATE UNIQUE INDEX uq_settlement_bill_finance_repay
    ON settlement_bill (biz_id)
    WHERE biz_type = '融资还款';

COMMENT ON TABLE settlement_bill IS '统一应收应付结算单：一笔应收或应付对应一张结算单';
COMMENT ON COLUMN settlement_bill.settle_direction IS '结算方向：应收/应付';
COMMENT ON COLUMN settlement_bill.party_type IS '往来对象类型：客户或供应商；';
COMMENT ON COLUMN settlement_bill.customer_id IS '客户ID，party_type=客户时必填';
COMMENT ON COLUMN settlement_bill.supplier_id IS'供应商I D，party_type=供应商时必填';
COMMENT ON COLUMN settlement_bill.biz_type IS '业务类型';
COMMENT ON COLUMN settlement_bill.biz_id IS '业务单据ID';
COMMENT ON COLUMN settlement_bill.due_amount IS '应结金额（元），本单应收/应付总额';
COMMENT ON COLUMN settlement_bill.paid_amount IS '已结金额（元），净额，等于该单下正常流水金额减去退款流水金额';
COMMENT ON COLUMN settlement_bill.unpaid_amount IS '未结金额（元）';
COMMENT ON COLUMN settlement_bill.due_date IS '应结日期/到期日';
COMMENT ON COLUMN settlement_bill.status IS '结算状态：未结/部分结清/已结清/逾期/取消=作废，要求金额清零';


CREATE TABLE payment_record (
    payment_id          serial        NOT NULL,
    bill_id             integer       NOT NULL,
    pay_direction       varchar(10)   NOT NULL,
    amount              numeric(12,2) NOT NULL,
    pay_method          varchar(20)   DEFAULT NULL,
    pay_time            timestamp     NOT NULL DEFAULT now(),
    external_trade_no   varchar(80)   DEFAULT NULL,
    is_refund           boolean       NOT NULL DEFAULT false,
    operator_staff_id   integer       DEFAULT NULL,
    update_time         timestamp     NOT NULL DEFAULT now(),
    CONSTRAINT pk_payment_record PRIMARY KEY (payment_id),
    CONSTRAINT chk_pay_direction CHECK (pay_direction IN ('收款','付款')),
    CONSTRAINT chk_payment_amount CHECK (amount > 0)
);

COMMENT ON TABLE payment_record IS '统一收付款流水表：记录每一次真实资金动作，一笔流水只冲销一张结算单，一张结算单可有多笔流水';
COMMENT ON COLUMN payment_record.bill_id IS '结算单ID，一笔流水只对应一张结算单';
COMMENT ON COLUMN payment_record.pay_direction IS '资金实际流向：收款/付款';
COMMENT ON COLUMN payment_record.amount IS '本次资金金额（元)';
COMMENT ON COLUMN payment_record.pay_method IS '支付方式：现金、POS、银行转账、微信、支付宝等';
COMMENT ON COLUMN payment_record.pay_time IS '实际资金发生时间';
COMMENT ON COLUMN payment_record.external_trade_no IS '外部交易号，如银行流水号、支付平台交易号';
COMMENT ON COLUMN payment_record.is_refund IS '是否退款冲回：false=正常收付；true=退款。为true时';
COMMENT ON COLUMN payment_record.operator_staff_id IS '经办员工ID';
COMMENT ON COLUMN payment_record.update_time IS '记录更新时间；退款新增记录，不修改原记录';

-- -----------------------------------------------------------------------------
-- 8. 外键约束
-- -----------------------------------------------------------------------------

ALTER TABLE city_info
    ADD CONSTRAINT fk_city_country FOREIGN KEY (country_id)
    REFERENCES country_info (country_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE address_info
    ADD CONSTRAINT fk_address_city FOREIGN KEY (city_id)
    REFERENCES city_info (city_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;


ALTER TABLE service_staff
    ADD CONSTRAINT fk_staff_address FOREIGN KEY (address_id)
    REFERENCES address_info (address_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

-- 先禁用外键，插入数据后再添加，循环依赖数据插入不了
--ALTER TABLE service_staff
--    ADD CONSTRAINT fk_staff_branch FOREIGN KEY (branch_id)
--    REFERENCES branch_info (branch_id)
--    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE branch_info
    ADD CONSTRAINT fk_branch_address FOREIGN KEY (address_id)
    REFERENCES address_info (address_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

--ALTER TABLE branch_info
--    ADD CONSTRAINT fk_branch_manager FOREIGN KEY (manager_staff_id)
--    REFERENCES service_staff (staff_id)
--    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE car_info
    ADD CONSTRAINT fk_car_supplier FOREIGN KEY (supplier_id)
    REFERENCES supplier (supplier_id)
    ON UPDATE CASCADE ON DELETE SET NULL;

ALTER TABLE vehicle_stock
    ADD CONSTRAINT fk_stock_car FOREIGN KEY (car_id)
    REFERENCES car_info (car_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE vehicle_stock
    ADD CONSTRAINT fk_stock_branch FOREIGN KEY (branch_id)
    REFERENCES branch_info (branch_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE customer_info
    ADD CONSTRAINT fk_customer_address FOREIGN KEY (address_id)
    REFERENCES address_info (address_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE customer_info
    ADD CONSTRAINT fk_customer_branch FOREIGN KEY (reg_branch_id)
    REFERENCES branch_info (branch_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE rent_order
    ADD CONSTRAINT fk_rent_order_stock FOREIGN KEY (stock_id)
    REFERENCES vehicle_stock (stock_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE rent_order
    ADD CONSTRAINT fk_rent_order_customer FOREIGN KEY (customer_id)
    REFERENCES customer_info (customer_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE rent_order
    ADD CONSTRAINT fk_rent_order_staff FOREIGN KEY (service_staff_id)
    REFERENCES service_staff (staff_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE rent_order
    ADD CONSTRAINT fk_rent_order_pickup_branch FOREIGN KEY (pickup_branch_id)
    REFERENCES branch_info (branch_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE rent_order
    ADD CONSTRAINT fk_rent_order_return_branch FOREIGN KEY (return_branch_id)
    REFERENCES branch_info (branch_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE finance_contract
    ADD CONSTRAINT fk_finance_contract_customer FOREIGN KEY (customer_id)
    REFERENCES customer_info (customer_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE finance_contract
    ADD CONSTRAINT fk_finance_contract_car FOREIGN KEY (car_id)
    REFERENCES car_info (car_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE finance_contract
    ADD CONSTRAINT fk_finance_contract_product FOREIGN KEY (product_id)
    REFERENCES finance_product (product_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE finance_repay_plan
    ADD CONSTRAINT fk_repay_plan_contract FOREIGN KEY (finance_contract_id)
    REFERENCES finance_contract (finance_contract_id)
    ON UPDATE CASCADE ON DELETE CASCADE;

ALTER TABLE sales_order
    ADD CONSTRAINT fk_sales_order_customer FOREIGN KEY (customer_id)
    REFERENCES customer_info (customer_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE sales_order
    ADD CONSTRAINT fk_sales_order_car FOREIGN KEY (car_id)
    REFERENCES car_info (car_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE sales_order
    ADD CONSTRAINT fk_sales_order_branch FOREIGN KEY (sales_branch_id)
    REFERENCES branch_info (branch_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE sales_order
    ADD CONSTRAINT fk_sales_order_staff FOREIGN KEY (sales_staff_id)
    REFERENCES service_staff (staff_id)
    ON UPDATE CASCADE ON DELETE SET NULL;

ALTER TABLE purchase_record
    ADD CONSTRAINT fk_purchase_car FOREIGN KEY (car_id)
    REFERENCES car_info (car_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE purchase_record
    ADD CONSTRAINT fk_purchase_supplier FOREIGN KEY (supplier_id)
    REFERENCES supplier (supplier_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE purchase_record
    ADD CONSTRAINT fk_purchase_branch FOREIGN KEY (purchase_branch_id)
    REFERENCES branch_info (branch_id)
    ON UPDATE CASCADE ON DELETE SET NULL;

ALTER TABLE vehicle_disposal
    ADD CONSTRAINT fk_disposal_car FOREIGN KEY (car_id)
    REFERENCES car_info (car_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE vehicle_disposal
    ADD CONSTRAINT fk_disposal_sales_order FOREIGN KEY (sales_order_id)
    REFERENCES sales_order (sales_order_id)
    ON UPDATE CASCADE ON DELETE SET NULL;

ALTER TABLE maintenance_order
    ADD CONSTRAINT fk_maintenance_car FOREIGN KEY (car_id)
    REFERENCES car_info (car_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE maintenance_order
    ADD CONSTRAINT fk_maintenance_supplier FOREIGN KEY (supplier_id)
    REFERENCES supplier (supplier_id)
    ON UPDATE CASCADE ON DELETE SET NULL;

ALTER TABLE maintenance_order
    ADD CONSTRAINT fk_maintenance_branch FOREIGN KEY (branch_id)
    REFERENCES branch_info (branch_id)
    ON UPDATE CASCADE ON DELETE SET NULL;

ALTER TABLE maintenance_order
    ADD CONSTRAINT fk_maintenance_rent_order FOREIGN KEY (rent_order_id)
    REFERENCES rent_order (order_id)
    ON UPDATE CASCADE ON DELETE SET NULL;

ALTER TABLE insurance_record
    ADD CONSTRAINT fk_insurance_car FOREIGN KEY (car_id)
    REFERENCES car_info (car_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE insurance_record
    ADD CONSTRAINT fk_insurance_supplier FOREIGN KEY (insurer_supplier_id)
    REFERENCES supplier (supplier_id)
    ON UPDATE CASCADE ON DELETE SET NULL;

ALTER TABLE insurance_record
    ADD CONSTRAINT fk_insurance_maintenance FOREIGN KEY (maintenance_order_id)
    REFERENCES maintenance_order (maintenance_id)
    ON UPDATE CASCADE ON DELETE SET NULL;

ALTER TABLE settlement_bill
    ADD CONSTRAINT fk_settlement_customer FOREIGN KEY (customer_id)
    REFERENCES customer_info (customer_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE settlement_bill
    ADD CONSTRAINT fk_settlement_supplier FOREIGN KEY (supplier_id)
    REFERENCES supplier (supplier_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE payment_record
    ADD CONSTRAINT fk_payment_bill FOREIGN KEY (bill_id)
    REFERENCES settlement_bill (bill_id)
    ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE payment_record
    ADD CONSTRAINT fk_payment_staff FOREIGN KEY (operator_staff_id)
    REFERENCES service_staff (staff_id)
    ON UPDATE CASCADE ON DELETE SET NULL;


-- -----------------------------------------------------------------------------
-- 9. 索引
-- -----------------------------------------------------------------------------

CREATE INDEX idx_city_country ON city_info (country_id);
CREATE INDEX idx_address_city ON address_info (city_id);

CREATE INDEX idx_staff_address ON service_staff (address_id);
CREATE INDEX idx_staff_branch ON service_staff (branch_id);
CREATE INDEX idx_address_info ON branch_info (address_id);
CREATE INDEX idx_branch_manager ON branch_info (manager_staff_id);

CREATE INDEX idx_car_supplier ON car_info (supplier_id);
CREATE INDEX idx_car_grade ON car_info (car_grade);
CREATE INDEX idx_car_brand_model ON car_info (brand, series, model);

CREATE INDEX idx_stock_car ON vehicle_stock (car_id);
CREATE INDEX idx_stock_branch ON vehicle_stock (branch_id);
CREATE INDEX idx_stock_status ON vehicle_stock (stock_status);
CREATE UNIQUE INDEX uq_vehicle_stock_car_valid
    ON vehicle_stock (car_id)
    WHERE is_valid;

CREATE INDEX idx_customer_address ON customer_info (address_id);
CREATE INDEX idx_customer_branch ON customer_info (reg_branch_id);
CREATE INDEX idx_customer_last_name ON customer_info (last_name);

CREATE INDEX idx_rent_order_stock ON rent_order (stock_id);
CREATE INDEX idx_rent_order_customer ON rent_order (customer_id);
CREATE INDEX idx_rent_order_staff ON rent_order (service_staff_id);
CREATE INDEX idx_rent_order_start ON rent_order (rent_start_time);
CREATE INDEX idx_rent_order_end ON rent_order (rent_end_time);
CREATE INDEX idx_rent_order_status ON rent_order (order_status);

CREATE INDEX idx_finance_contract_customer ON finance_contract (customer_id);
CREATE INDEX idx_finance_contract_car ON finance_contract (car_id);
CREATE INDEX idx_finance_contract_product ON finance_contract (product_id);
CREATE INDEX idx_finance_contract_status ON finance_contract (contract_status);

CREATE INDEX idx_repay_plan_contract ON finance_repay_plan (finance_contract_id);
CREATE INDEX idx_repay_plan_due ON finance_repay_plan (due_date);
CREATE INDEX idx_repay_plan_status ON finance_repay_plan (status);

CREATE INDEX idx_sales_order_customer ON sales_order (customer_id);
CREATE INDEX idx_sales_order_car ON sales_order (car_id);
CREATE INDEX idx_sales_order_branch ON sales_order (sales_branch_id);
CREATE INDEX idx_sales_order_staff ON sales_order (sales_staff_id);
CREATE INDEX idx_sales_order_status ON sales_order (order_status);
CREATE INDEX idx_sales_order_channel ON sales_order (channel_name, channel_type);

CREATE INDEX idx_purchase_car ON purchase_record (car_id);
CREATE INDEX idx_purchase_supplier ON purchase_record (supplier_id);
CREATE INDEX idx_purchase_time ON purchase_record (purchase_time);

CREATE INDEX idx_disposal_car ON vehicle_disposal (car_id);
CREATE INDEX idx_disposal_status ON vehicle_disposal (status);
CREATE INDEX idx_disposal_sales_order ON vehicle_disposal (sales_order_id);

CREATE INDEX idx_maintenance_car ON maintenance_order (car_id);
CREATE INDEX idx_maintenance_supplier ON maintenance_order (supplier_id);
CREATE INDEX idx_maintenance_rent_order ON maintenance_order (rent_order_id);
CREATE INDEX idx_maintenance_status ON maintenance_order (status);

CREATE INDEX idx_insurance_car ON insurance_record (car_id);
CREATE INDEX idx_insurance_supplier ON insurance_record (insurer_supplier_id);
CREATE INDEX idx_insurance_maintenance ON insurance_record (maintenance_order_id);
CREATE INDEX idx_insurance_status ON insurance_record (status);

CREATE INDEX idx_settlement_customer ON settlement_bill (customer_id);
CREATE INDEX idx_settlement_supplier ON settlement_bill (supplier_id);
CREATE INDEX idx_settlement_biz ON settlement_bill (biz_type, biz_id);
CREATE INDEX idx_settlement_status ON settlement_bill (status);
CREATE INDEX idx_settlement_due ON settlement_bill (due_date);

CREATE INDEX idx_payment_bill ON payment_record (bill_id);
CREATE INDEX idx_payment_time ON payment_record (pay_time);
CREATE INDEX idx_payment_direction ON payment_record (pay_direction);


-- -----------------------------------------------------------------------------
-- 10. 自动维护 update_time
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION set_update_time() RETURNS trigger AS $$
BEGIN
    NEW.update_time = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'country_info','city_info','address_info','supplier','branch_info',
        'service_staff','car_info','vehicle_stock','customer_info','rent_order',
        'finance_product','finance_contract','finance_repay_plan','sales_order',
        'purchase_record','vehicle_disposal','maintenance_order','insurance_record',
        'settlement_bill','payment_record'
    ]
    LOOP
        EXECUTE format(
            'CREATE TRIGGER trg_%s_update_time BEFORE UPDATE ON %I
             FOR EACH ROW EXECUTE FUNCTION set_update_time()',
            t, t
        );
    END LOOP;
END $$;


-- 矛盾检查
CREATE OR REPLACE FUNCTION trg_check_stock_listable() RETURNS trigger AS $$
DECLARE
    v_rentable boolean;
    v_sellable boolean;
BEGIN
    SELECT is_rentable, is_sellable INTO v_rentable, v_sellable
    FROM car_info WHERE car_id = NEW.car_id;

    IF NEW.is_rent_listed AND NOT v_rentable THEN
        RAISE EXCEPTION '车辆 % 资产资格不可租，不能加入租赁池', NEW.car_id;
    END IF;
    IF NEW.is_sale_listed AND NOT v_sellable THEN
        RAISE EXCEPTION '车辆 % 资产资格不可售，不能加入销售池', NEW.car_id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_vehicle_stock_listable
BEFORE INSERT OR UPDATE ON vehicle_stock
FOR EACH ROW EXECUTE FUNCTION trg_check_stock_listable();