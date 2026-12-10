// @ts-ignore
/* eslint-disable */
import request from '@/request'

/** List Roles GET /api/role/list */
export async function listRolesApiRoleListGet(options?: { [key: string]: any }) {
  return request<API.BaseResponseListRoleVO_>('/api/role/list', {
    method: 'GET',
    ...(options || {}),
  })
}

/** List Role Members GET /api/role/members */
export async function listRoleMembersApiRoleMembersGet(
  params: API.listRoleMembersApiRoleMembersGetParams,
  options?: { [key: string]: any }
) {
  return request<API.BaseResponseListRoleMemberVO_>('/api/role/members', {
    method: 'GET',
    params: {
      ...params,
    },
    ...(options || {}),
  })
}

/** Add Role POST /api/role/add */
export async function addRoleApiRoleAddPost(
  body: API.RoleAddRequest,
  options?: { [key: string]: any }
) {
  return request<API.BaseResponseNumber_>('/api/role/add', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    data: body,
    ...(options || {}),
  })
}

/** Add Role Member POST /api/role/member/add */
export async function addRoleMemberApiRoleMemberAddPost(
  body: API.RoleMemberRequest,
  options?: { [key: string]: any }
) {
  return request<API.BaseResponseBool_>('/api/role/member/add', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    data: body,
    ...(options || {}),
  })
}

/** Remove Role Member POST /api/role/member/remove */
export async function removeRoleMemberApiRoleMemberRemovePost(
  body: API.RoleMemberRequest,
  options?: { [key: string]: any }
) {
  return request<API.BaseResponseBool_>('/api/role/member/remove', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    data: body,
    ...(options || {}),
  })
}

/** Set Role Members POST /api/role/members/set */
export async function setRoleMembersApiRoleMembersSetPost(
  body: API.RoleMembersSetRequest,
  options?: { [key: string]: any }
) {
  return request<API.BaseResponseBool_>('/api/role/members/set', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    data: body,
    ...(options || {}),
  })
}
