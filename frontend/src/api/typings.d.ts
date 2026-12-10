declare namespace API {
  type AppDatasetVO = {
    dbName?: string | null
    schemaName?: string | null
    label?: string | null
  }

  type DatasetRef = {
    dbName: string
    schemaName: string
  }

  type AppVO = {
    id?: string | null
    appName?: string | null
    owner?: string | null
    /** 属主用户名 */
    ownerName?: string | null
    /** 项目自建 schema 名（非业务库） */
    schemaName?: string | null
    /** 项目可访问的业务库授权 */
    datasets?: AppDatasetVO[] | null
    createTime?: string | null
    updateTime?: string | null
  }

  type AppMemberVO = {
    appId?: string | null
    userId?: string | null
    userName?: string | null
    userAccount?: string | null
    createTime?: string | null
  }

  type BaseResponseBool_ = {
    /** Code */
    code: number
    /** Data */
    data?: boolean | null
    /** Message */
    message: string
  }

  type BaseResponseLoginUserVO_ = {
    /** Code */
    code: number
    data?: LoginUserVO | null
    /** Message */
    message: string
  }

  type BaseResponsePageDataUserVO_ = {
    /** Code */
    code: number
    data?: PageDataUserVO_ | null
    /** Message */
    message: string
  }

  type BaseResponseListRoleVO_ = {
    /** Code */
    code: number
    data?: RoleVO[] | null
    /** Message */
    message: string
  }

  type BaseResponseListRoleMemberVO_ = {
    /** Code */
    code: number
    data?: RoleMemberVO[] | null
    /** Message */
    message: string
  }

  type BaseResponseNumber_ = {
    code: number
    data?: number | null
    message: string
  }

  type RoleVO = {
    /** 自增主键 */
    id?: number | null
    /** 角色编码 */
    roleCode?: string | null
    /** 角色名称 */
    roleName?: string | null
    /** 类型：系统/业务 */
    roleType?: string | null
    description?: string | null
    createTime?: string | null
  }

  type RoleMemberVO = {
    userId?: string | null
    userAccount?: string | null
    userName?: string | null
  }

  type RoleAddRequest = {
    /** 小写字母、数字、下划线，以字母开头 */
    roleCode: string
    roleName: string
    /** 角色类型：系统 / 业务 */
    roleType?: string | null
    description?: string | null
  }

  type RoleMemberRequest = {
    roleCode: string
    userId: string
  }

  type RoleMembersSetRequest = {
    roleCode: string
    userIds: string[]
  }

  type listRoleMembersApiRoleMembersGetParams = {
    roleCode: string
  }

  type BaseResponseStr_ = {
    /** Code */
    code: number
    /** Data */
    data?: string | null
    /** Message */
    message: string
  }

  type BaseResponseUserRawVO_ = {
    /** Code */
    code: number
    data?: UserRawVO | null
    /** Message */
    message: string
  }

  type BaseResponseUserVO_ = {
    /** Code */
    code: number
    data?: UserVO | null
    /** Message */
    message: string
  }

  type chatToGenCodeGetApiAppChatGenCodeGetParams = {
    appId: string
    message: string
    sessionId?: string
    requestId?: string
  }

  type DeleteRequest = {
    /** Id */
    id: string
  }

  type downloadAppCodeApiAppDownloadAppIdGetParams = {
    app_id: string
  }

  type getAppApiAppAppIdGetParams = {
    app_id: string
  }

  type getAppVoApiAppGetVoGetParams = {
    id: string
  }

  type listAppMembersApiAppMemberListAppIdGetParams = {
    app_id: string
  }

  type listAppDatasetsApiAppDatasetsAppIdGetParams = {
    app_id: string
  }

  type getAppVoByAdminApiAppAdminGetVoGetParams = {
    id: string
  }

  type getUserByIdApiUserGetGetParams = {
    id: string
  }

  type getUserVoByIdApiUserGetVoGetParams = {
    id: string
  }

  type HTTPValidationError = {
    /** Detail */
    detail?: ValidationError[]
  }

  type LoginUserVO = {
    /** Id */
    id?: string | null
    /** Useraccount */
    userAccount?: string | null
    /** Username */
    userName?: string | null
    /** Userprofile */
    userProfile?: string | null
    /** Userrole */
    userRole?: string | null
    /** 用户持有的新角色编码 */
    roleCodes?: string[] | null
    /** Createtime */
    createTime?: string | null
    /** Updatetime */
    updateTime?: string | null
  }

  type PageDataUserVO_ = {
    /** Records */
    records?: UserVO[]
    /** Pagenumber */
    pageNumber: number
    /** Pagesize */
    pageSize: number
    /** Totalpage */
    totalPage: number
    /** Totalrow */
    totalRow: number
    /** Optimizecountquery */
    optimizeCountQuery?: boolean
  }

  type UserAddRequest = {
    /** Username（必填，不再默认"无名"） */
    userName: string
    /** User Account */
    user_account: string
    /** Userprofile */
    userProfile?: string | null
    /** Userrole */
    userRole?: string | null
  }

  type UserLoginRequest = {
    /** Useraccount */
    userAccount: string
    /** Userpassword */
    userPassword: string
  }

  type UserQueryRequest = {
    /** Pagenum */
    pageNum?: number
    /** Pagesize */
    pageSize?: number
    /** Sortfield */
    sortField?: string | null
    /** Sortorder */
    sortOrder?: string | null
    /** Id */
    id?: string | null
    /** Username */
    userName?: string | null
    /** Useraccount */
    userAccount?: string | null
    /** Userprofile */
    userProfile?: string | null
    /** Userrole */
    userRole?: string | null
  }

  type UserRawVO = {
    /** Id */
    id?: string | null
    /** Useraccount */
    userAccount?: string | null
    /** Userpassword */
    userPassword?: string | null
    /** Username */
    userName?: string | null
    /** Userprofile */
    userProfile?: string | null
    /** Userrole */
    userRole?: string | null
    /** Userstatus */
    userStatus?: string | null
    /** Tokenquota */
    tokenQuota?: number | null
    /** Usedtokens */
    usedTokens?: number | null
    /** Edittime */
    editTime?: string | null
    /** Createtime */
    createTime?: string | null
    /** Updatetime */
    updateTime?: string | null
    /** Isdelete */
    isDelete?: number | null
  }

  type UserRegisterRequest = {
    /** Useraccount */
    userAccount: string
    /** Userpassword */
    userPassword: string
    /** Checkpassword */
    checkPassword: string
    /** Username（必填） */
    userName: string
  }

  type UserUpdateRequest = {
    /** Id */
    id: string
    /** Username */
    userName?: string | null
    /** Userprofile */
    userProfile?: string | null
    /** Userrole */
    userRole?: string | null
  }

  type UserVO = {
    /** Id */
    id?: string | null
    /** Useraccount */
    userAccount?: string | null
    /** Username */
    userName?: string | null
    /** Userprofile */
    userProfile?: string | null
    /** Userrole（兼容字段：admin / user） */
    userRole?: string | null
    /** 用户持有的全部角色编码 */
    roleCodes?: string[] | null
    /** Createtime */
    createTime?: string | null
  }

  type ValidationError = {
    /** Location */
    loc: (string | number)[]
    /** Message */
    msg: string
    /** Error Type */
    type: string
    /** Input */
    input?: any
    /** Context */
    ctx?: Record<string, any>
  }
}
